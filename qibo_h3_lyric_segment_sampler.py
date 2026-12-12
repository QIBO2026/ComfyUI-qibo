"""QIBO H3 歌词分段采样器（自包含实现）

LRC/SRT 字幕时间轴驱动的 MiniMax H3 分段视频生成节点，不依赖 ComfyUI-MiniMaxH3-TimelineDirector：
  - 解析 LRC 或 SRT 格式字幕，自动检测格式，按字幕行自动分段
  - 每段长度对齐 H3 的 5+17*n 帧规则
  - 段间重叠 + Drift-Control AV 保持画面连续过渡
  - 原音锁定：整首歌原始音频保留，每段截取对应时间区间
  - 参考图锚点：可选参考图作为每段首帧 keyframe，保持角色形象一致
  - 分段保存：每段自动保存视频(webp)和 latent(.pt)
  - manifest.json 记录每段歌词、时间、文件映射

仅依赖 ComfyUI 核心（comfy_extras.nodes_minimax_h3）和标准库。
"""

from __future__ import annotations

import json
import re
import os
import math
from pathlib import Path

import torch
import numpy as np
import folder_paths
import comfy.model_management
import comfy.sample
import comfy.samplers
import comfy.utils
import comfy.nested_tensor
import latent_preview
import node_helpers
from comfy_extras import nodes_minimax_h3 as h3_core
from comfy_extras.nodes_custom_sampler import Guider_Basic
from comfy_api.latest import io

H3_FPS = 24
AUDIO_LATENT_FPS = 40
FRAME_RESCALE = 5.0 / 3.0

NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}

_CATEGORY = "QIBO/H3"


# ---------------------------------------------------------------------------
# LRC 解析与分段规划
# ---------------------------------------------------------------------------

def _parse_lrc(lrc_text: str) -> list[dict]:
    lines = []
    pattern = re.compile(r"\[(\d{1,3}):(\d{1,2}(?:\.\d{1,3})?)\]\s*(.*)")
    for raw_line in (lrc_text or "").splitlines():
        match = pattern.match(raw_line.strip())
        if not match:
            continue
        minutes = int(match.group(1))
        seconds = float(match.group(2))
        text = match.group(3).strip()
        timestamp = minutes * 60.0 + seconds
        lines.append({"time": timestamp, "text": text})
    if not lines:
        raise ValueError("LRC 解析失败：未找到任何 [mm:ss.xx] 歌词行")
    lines.sort(key=lambda item: item["time"])
    return lines


def _parse_segment_images(subtitle_text: str) -> tuple[dict[int, str], dict[int, str]]:
    """解析扩展 LRC 格式中的 @@img:N=filename 和 @@ref:N=filename 行。
    返回 (img_map, ref_map)，键为段序号（1-based），值为 input 目录中的文件名。
    """
    img_map = {}
    ref_map = {}
    img_pattern = re.compile(r"@@img:(\d+)=(.+)")
    ref_pattern = re.compile(r"@@ref:(\d+)=(.+)")
    for raw_line in (subtitle_text or "").splitlines():
        line = raw_line.strip()
        m = img_pattern.match(line)
        if m:
            img_map[int(m.group(1))] = m.group(2).strip()
            continue
        m = ref_pattern.match(line)
        if m:
            ref_map[int(m.group(1))] = m.group(2).strip()
    return img_map, ref_map


def _load_segment_image(filename: str) -> torch.Tensor | None:
    """从 input 目录加载图片，返回 IMAGE tensor [1,H,W,C] 或 None。"""
    if not filename:
        return None
    try:
        from PIL import Image
        import numpy as np
        input_dir = folder_paths.get_input_directory()
        path = os.path.join(input_dir, filename)
        if not os.path.isfile(path):
            print(f"[QIBOH3LyricSegmentSampler] 段图片不存在: {path}")
            return None
        img = Image.open(path).convert("RGB")
        arr = np.array(img).astype(np.float32) / 255.0
        return torch.from_numpy(arr).unsqueeze(0)
    except Exception as e:
        print(f"[QIBOH3LyricSegmentSampler] 加载段图片失败 {filename}: {e}")
        return None


def _parse_srt(srt_text: str) -> list[dict]:
    lines = []
    pattern = re.compile(
        r"(\d+)\s*\n"
        r"(\d{2}):(\d{2}):(\d{2}),(\d{3})\s*-->\s*"
        r"(\d{2}):(\d{2}):(\d{2}),(\d{3})\s*\n"
        r"((?:[^\n]+\n?)+?)(?:\n\n|\n*$|\Z)"
    )
    for match in pattern.finditer(srt_text or ""):
        start_time = (
            int(match.group(2)) * 3600
            + int(match.group(3)) * 60
            + int(match.group(4))
            + int(match.group(5)) / 1000.0
        )
        end_time = (
            int(match.group(6)) * 3600
            + int(match.group(7)) * 60
            + int(match.group(8))
            + int(match.group(9)) / 1000.0
        )
        text = match.group(10).strip()
        lines.append({"time": start_time, "end_time": end_time, "text": text})
    if not lines:
        raise ValueError("SRT 解析失败：未找到任何字幕条目")
    lines.sort(key=lambda item: item["time"])
    return lines


def _parse_subtitle(subtitle_text: str) -> list[dict]:
    if "-->" in (subtitle_text or ""):
        return _parse_srt(subtitle_text)
    return _parse_lrc(subtitle_text)


def _get_audio_duration(audio_path: str) -> float | None:
    if not audio_path or not os.path.isfile(audio_path):
        return None
    try:
        import av
        with av.open(audio_path) as container:
            if container.streams.audio:
                stream = container.streams.audio[0]
                if stream.duration is not None and stream.time_base:
                    return float(stream.duration * stream.time_base)
            if container.streams.video:
                stream = container.streams.video[0]
                if stream.duration is not None and stream.time_base:
                    return float(stream.duration * stream.time_base)
    except Exception:
        pass
    return None


def _audio_dict_duration(audio: dict) -> float | None:
    waveform = audio.get("waveform") if isinstance(audio, dict) else None
    sample_rate = int(audio.get("sample_rate", 0)) if isinstance(audio, dict) else 0
    if waveform is None or sample_rate <= 0:
        return None
    return float(waveform.shape[-1]) / float(sample_rate)


def _audio_dict_interval(audio: dict, start: float, duration: float) -> dict | None:
    waveform = audio.get("waveform") if isinstance(audio, dict) else None
    sample_rate = int(audio.get("sample_rate", 0)) if isinstance(audio, dict) else 0
    if waveform is None or sample_rate <= 0:
        return None
    start = max(0.0, float(start))
    end = start + max(0.0, float(duration))
    begin = max(0, int(round(start * sample_rate)))
    finish = min(waveform.shape[-1], int(round(end * sample_rate)))
    if finish <= begin:
        return None
    return {
        "waveform": waveform[..., begin:finish].clone(),
        "sample_rate": sample_rate,
    }


def _build_segments_from_subtitle(
    subtitle_text: str,
    audio_path: str,
    overlap_frames: int,
    width: int,
    height: int,
    reference_audio: dict | None = None,
    img_map: dict[int, str] | None = None,
    ref_map: dict[int, str] | None = None,
) -> list[dict]:
    lyrics = _parse_subtitle(subtitle_text)
    if reference_audio is not None:
        audio_duration = _audio_dict_duration(reference_audio)
    else:
        audio_duration = _get_audio_duration(audio_path) if audio_path else None

    img_map = img_map or {}
    ref_map = ref_map or {}

    segments = []
    for index, lyric in enumerate(lyrics):
        start_time = lyric["time"]
        if "end_time" in lyric:
            end_time = lyric["end_time"]
        elif index + 1 < len(lyrics):
            end_time = lyrics[index + 1]["time"]
        elif audio_duration is not None:
            end_time = audio_duration
        else:
            end_time = start_time + 5.0

        raw_duration = max(0.21, end_time - start_time)
        frame_count = h3_core.align_frame_count(max(5, round(raw_duration * H3_FPS)))
        actual_duration = frame_count / H3_FPS

        seg_num = index + 1
        segments.append({
            "index": seg_num,
            "lyric": lyric["text"],
            "start_time": round(start_time, 3),
            "end_time": round(start_time + actual_duration, 3),
            "raw_duration": round(raw_duration, 3),
            "frame_count": frame_count,
            "actual_duration": round(actual_duration, 3),
            "width": width,
            "height": height,
            "image_file": img_map.get(seg_num, ""),
            "ref_file": ref_map.get(seg_num, ""),
        })

    actual_overlap = _valid_guide_frames(int(overlap_frames))
    for index, segment in enumerate(segments):
        seg_overlap = actual_overlap if index > 0 and actual_overlap > 0 else 0
        if seg_overlap > 0 and segment["frame_count"] <= seg_overlap:
            min_frames = seg_overlap + 1
            aligned = h3_core.align_frame_count(min_frames)
            if aligned <= seg_overlap:
                aligned = seg_overlap + 17
            segment["frame_count"] = aligned
            segment["actual_duration"] = round(aligned / H3_FPS, 3)
            segment["end_time"] = round(segment["start_time"] + segment["actual_duration"], 3)
        segment["overlap_frames"] = seg_overlap

    return segments


def _valid_guide_frames(requested: int) -> int:
    if requested < 5:
        return 1
    while requested % 17 != 5:
        requested -= 1
    return max(1, requested)


def _video_latent_t(frame_count: int) -> int:
    return h3_core.video_latent_t(frame_count)


# ---------------------------------------------------------------------------
# H3 AV Latent 创建与 Conditioning
# ---------------------------------------------------------------------------

def _create_empty_av_latent(width: int, height: int, frame_count: int) -> dict:
    latent, _ = h3_core._empty_av_latent(width, height, frame_count)
    return latent


def _encode_ref_audio(audio_vae, audio: dict) -> tuple[torch.Tensor, int]:
    waveform = audio["waveform"]
    sr = audio["sample_rate"]
    vae_sr = getattr(audio_vae, "audio_sample_rate", 32000)
    if sr != vae_sr:
        import comfy.audio
        waveform = comfy.audio.resample(waveform, sr, vae_sr)
    z = audio_vae.encode(waveform[:1].movedim(1, -1))
    return z, z.shape[-1]


def _create_conditioning(
    clip, vae, prompt: str, width: int, height: int, frame_count: int,
    reference_image: torch.Tensor | None = None,
    segment_image: torch.Tensor | None = None,
    segment_ref_image: torch.Tensor | None = None,
    audio_vae=None, audio_interval: dict | None = None,
):
    latent = _create_empty_av_latent(width, height, frame_count)
    images_for_tokens = []
    keyframes = []

    keyframe_img = segment_image if segment_image is not None else reference_image
    token_img = segment_ref_image if segment_ref_image is not None else keyframe_img

    if token_img is not None:
        ref_img = h3_core._resize(token_img[:1], width, height, "center")
        images_for_tokens.append(ref_img)

    keyframe = {"resolved_frame_index": 0}
    if keyframe_img is not None:
        ref_img = h3_core._resize(keyframe_img[:1], width, height, "center")
        keyframe["latent"] = vae.encode(ref_img)

    if audio_interval is not None and audio_vae is not None:
        audio_latent, ref_audio_t = _encode_ref_audio(audio_vae, audio_interval)
        samples = latent["samples"]
        audio_target_t = samples.tensors[1].shape[-1]
        max_rt = math.floor(audio_target_t - FRAME_RESCALE * 0)
        if max_rt < 1:
            raise ValueError("音频太短，无法锚定到视频起始帧")
        if ref_audio_t > max_rt:
            audio_latent = audio_latent[..., :max_rt].clone()
        keyframe["audio_latent"] = audio_latent

    keyframes.append(keyframe)

    tokens = clip.tokenize(prompt, images=images_for_tokens)
    conditioning = clip.encode_from_tokens_scheduled(tokens)
    if keyframes:
        conditioning = node_helpers.conditioning_set_values(
            conditioning, {"minimax_keyframes": keyframes}
        )
    return conditioning, latent


# ---------------------------------------------------------------------------
# 线性时间噪声掩码（段间 Latent 连续性）
# ---------------------------------------------------------------------------

def _h3_streams(latent: dict, label: str = "latent"):
    samples = latent.get("samples") if isinstance(latent, dict) else None
    if samples is None or not getattr(samples, "is_nested", False):
        raise ValueError(f"{label} 必须是嵌套的 MiniMax H3 AV latent")
    tensors = getattr(samples, "tensors", ())
    if len(tensors) != 2 or tensors[0].ndim != 5 or tensors[0].shape[1] != 24:
        raise ValueError(f"{label} 不是有效的 MiniMax H3 AV latent")
    if tensors[1].ndim != 4 or tensors[1].shape[1] != 32:
        raise ValueError(f"{label} 不包含有效的 MiniMax H3 音频 latent")
    return tensors[0], tensors[1]


def _apply_linear_temporal_noise_mask(
    target_latent: dict,
    source_latent: dict,
    guide_frames: int,
    include_audio: bool = False,
    audio_soft_release: bool = False,
) -> tuple[dict, dict]:
    target_video, target_audio = _h3_streams(target_latent, "target_latent")
    source_video, source_audio = _h3_streams(source_latent, "source_latent")

    if target_video.shape[3:] != source_video.shape[3:]:
        raise ValueError(
            "线性时间掩码要求空间维度匹配；"
            f"源 {tuple(source_video.shape[3:])} -> 目标 {tuple(target_video.shape[3:])}"
        )

    actual_frames = _valid_guide_frames(int(guide_frames))
    video_tokens = _video_latent_t(actual_frames)
    max_tokens = min(source_video.shape[2], target_video.shape[2]) - 1
    if max_tokens < 1:
        raise ValueError(
            "源或目标 latent 太短，无法进行线性重叠"
        )
    while video_tokens > max_tokens and actual_frames > 1:
        actual_frames = _valid_guide_frames(actual_frames - 1)
        video_tokens = _video_latent_t(actual_frames)
    if video_tokens > source_video.shape[2] or video_tokens > target_video.shape[2]:
        raise ValueError(
            f"源或目标 latent 无法容纳 {actual_frames} 帧线性重叠（需 {video_tokens} 视频令牌）"
        )

    video = target_video.clone()
    video_tail = source_video[:1, :, -video_tokens:, :, :].to(
        device=video.device, dtype=video.dtype
    )
    video[:, :, :video_tokens, :, :] = video_tail.expand(
        video.shape[0], -1, -1, -1, -1
    )
    video_mask = torch.ones(
        (1, 1, target_video.shape[2], 1, 1),
        dtype=torch.float32,
        device=target_video.device,
    )
    video_ramp = torch.linspace(
        0.0, 1.0, steps=video_tokens,
        dtype=video_mask.dtype, device=video_mask.device,
    )
    video_mask[:, :, :video_tokens, :, :] = video_ramp.reshape(1, 1, -1, 1, 1)

    audio = target_audio.clone()
    audio_mask = torch.ones(
        (1, 1, 1, target_audio.shape[-1]),
        dtype=torch.float32,
        device=target_audio.device,
    )
    audio_tokens = 0
    if include_audio:
        audio_tokens = min(
            round(actual_frames * AUDIO_LATENT_FPS / H3_FPS),
            source_audio.shape[-1],
            target_audio.shape[-1],
        )
        if audio_tokens < 1:
            raise ValueError("源或目标 H3 音频 latent 太短，无法进行线性音频重叠")
        audio_tail = source_audio[:1, :, :, -audio_tokens:].to(
            device=audio.device, dtype=audio.dtype
        )
        audio[..., :audio_tokens] = audio_tail.expand(audio.shape[0], -1, -1, -1)
        if audio_soft_release:
            audio_ramp = torch.zeros(
                audio_tokens, dtype=audio_mask.dtype, device=audio_mask.device
            )
            release_tokens = min(8, audio_tokens)
            indices = torch.arange(
                1, release_tokens + 1,
                dtype=audio_mask.dtype, device=audio_mask.device,
            )
            audio_ramp[-release_tokens:] = 0.5 - 0.5 * torch.cos(
                torch.pi * indices / float(release_tokens)
            )
        else:
            audio_ramp = torch.linspace(
                0.0, 1.0, steps=audio_tokens,
                dtype=audio_mask.dtype, device=audio_mask.device,
            )
        audio_mask[..., :audio_tokens] = audio_ramp.reshape(1, 1, 1, -1)

    output = dict(target_latent)
    output["samples"] = comfy.nested_tensor.NestedTensor((video, audio))
    output["noise_mask"] = comfy.nested_tensor.NestedTensor((video_mask, audio_mask))
    return output, {
        "frames": actual_frames,
        "video_tokens": video_tokens,
        "audio_tokens": audio_tokens,
    }


# ---------------------------------------------------------------------------
# Drift-Control AV（动态前缀去噪掩码）
# ---------------------------------------------------------------------------

DRIFT_CONTROL_VIDEO_STEPS = 12
DRIFT_CONTROL_TAPER_STEPS = 4
_WRAPPER_KEY = "qibo_h3_lyric_drift_control_av"


def _schedule_values(sigmas) -> tuple[float, ...]:
    if torch.is_tensor(sigmas):
        values = sigmas.detach().float().reshape(-1).cpu()
    else:
        values = sigmas or ()
    normalized = []
    for value in values:
        number = float(value)
        if math.isfinite(number) and number >= 0.0:
            normalized.append(number)
    return tuple(sorted(set(normalized), reverse=True))


def _drift_control_step_count(sigmas) -> int:
    return max(0, len(_schedule_values(sigmas)) - 1)


def _next_schedule_sigma(current_sigma: float, sigmas) -> float:
    current = float(current_sigma)
    if not math.isfinite(current) or current <= 0.0:
        return 0.0
    tolerance = max(1e-7, abs(current) * 1e-6)
    for candidate in _schedule_values(sigmas):
        if candidate < current - tolerance:
            return candidate
    return 0.0


def _matched_noise_ratio(current_sigma: float, sigmas) -> float:
    current = float(current_sigma)
    if not math.isfinite(current) or current <= 0.0:
        return 0.0
    return max(0.0, min(1.0, _next_schedule_sigma(current, sigmas) / current))


def _temporal_prefix_weights(
    prefix_steps: int = DRIFT_CONTROL_VIDEO_STEPS,
    taper_steps: int = DRIFT_CONTROL_TAPER_STEPS,
) -> tuple[float, ...]:
    count = int(prefix_steps)
    taper = int(taper_steps)
    if count < 1:
        raise ValueError("Drift-Control AV 前缀步数必须为正")
    if taper < 1 or taper > count:
        raise ValueError("Drift-Control AV 渐缩步数必须在前缀范围内")
    weights = [1.0] * (count - taper)
    weights.extend(
        float(taper - offset - 1) / float(taper)
        for offset in range(taper)
    )
    return tuple(weights)


def _apply_dynamic_prefix_mask(
    packed_mask: torch.Tensor,
    video_shape: tuple[int, ...],
    ratio: float,
    prefix_steps: int = DRIFT_CONTROL_VIDEO_STEPS,
    taper_steps: int = DRIFT_CONTROL_TAPER_STEPS,
) -> tuple[torch.Tensor, torch.Tensor]:
    if not torch.is_tensor(packed_mask) or packed_mask.ndim != 3:
        raise ValueError("Drift-Control AV 期望打包的去噪掩码形状 [B,1,N]")
    shape = tuple(int(value) for value in video_shape)
    if len(shape) != 5 or shape[0] != int(packed_mask.shape[0]):
        raise ValueError(f"Drift-Control AV 期望视频 latent [B,C,T,H,W]，得到 {shape}")
    if prefix_steps < 1 or prefix_steps > shape[2]:
        raise ValueError("Drift-Control AV 前缀不适合目标 latent")

    video_elements = math.prod(shape[1:])
    if int(packed_mask.shape[-1]) < video_elements:
        raise ValueError("Drift-Control AV 打包掩码短于其视频流")

    output = packed_mask.clone()
    video_mask = output[..., :video_elements].reshape(shape)
    weights = torch.tensor(
        _temporal_prefix_weights(prefix_steps, taper_steps),
        device=video_mask.device,
        dtype=video_mask.dtype,
    ).mul_(float(max(0.0, min(1.0, ratio))))
    video_mask[:, :, :prefix_steps] = weights.view(1, 1, prefix_steps, 1, 1)
    h3_video_mask = torch.ceil(video_mask[:, :1].float() * 256.0) / 256.0
    return output, h3_video_mask


class _DriftControlMaskState:
    def __init__(
        self, video_shape: tuple[int, ...], audio_shape: tuple[int, ...],
        sigmas, prefix_steps: int,
    ):
        self.video_shape = tuple(int(value) for value in video_shape)
        self.audio_shape = tuple(int(value) for value in audio_shape)
        self.sigmas = _schedule_values(sigmas)
        self.prefix_steps = int(prefix_steps)
        self.current_packed_mask: torch.Tensor | None = None
        self.current_video_mask: torch.Tensor | None = None
        self.current_audio_mask: torch.Tensor | None = None

    def _update_masks(self, sigma: torch.Tensor, packed_mask: torch.Tensor) -> torch.Tensor:
        current = float(torch.as_tensor(sigma).detach().float().reshape(-1)[0])
        output, video_mask = _apply_dynamic_prefix_mask(
            packed_mask,
            self.video_shape,
            _matched_noise_ratio(current, self.sigmas),
            prefix_steps=self.prefix_steps,
            taper_steps=min(DRIFT_CONTROL_TAPER_STEPS, self.prefix_steps),
        )
        self.current_packed_mask = output
        self.current_video_mask = video_mask
        video_elements = math.prod(self.video_shape[1:])
        audio = output[..., video_elements:]
        if int(audio.numel()) != math.prod(self.audio_shape):
            raise ValueError("Drift-Control AV 打包掩码不匹配其音频流")
        self.current_audio_mask = audio.reshape(self.audio_shape)[:, :1].clone()
        return output

    def denoise_mask_function(
        self, sigma: torch.Tensor, denoise_mask: torch.Tensor,
        extra_options: dict | None = None,
    ) -> torch.Tensor:
        if not self.sigmas:
            self.sigmas = _schedule_values((extra_options or {}).get("sigmas", ()))
        return self._update_masks(sigma, denoise_mask)

    def apply_model_wrapper(self, executor, *args, **kwargs):
        sigma = args[1] if len(args) > 1 else kwargs.get("t")
        if sigma is None:
            raise ValueError("Drift-Control AV 模型调用没有 sigma")
        if self.current_packed_mask is not None:
            self._update_masks(sigma, self.current_packed_mask)
        if self.current_video_mask is not None:
            kwargs["denoise_mask"] = self.current_video_mask
        if self.current_audio_mask is not None:
            kwargs["audio_denoise_mask"] = self.current_audio_mask
        return executor(*args, **kwargs)


def _install_drift_control_av_model(model, latent: dict, sigmas, prefix_steps: int):
    if model is None or not callable(getattr(model, "clone", None)):
        raise ValueError("Drift-Control AV 需要 ComfyUI MODEL 输入")
    inner = getattr(model, "model", None)
    model_type = str(getattr(getattr(inner, "model_type", None), "name", ""))
    if model_type != "FLOW_AV" and inner.__class__.__name__ != "MiniMaxH3":
        raise ValueError("Drift-Control AV 需要 MiniMax H3 AV 模型")

    samples = latent.get("samples") if isinstance(latent, dict) else None
    if hasattr(samples, "unbind"):
        streams = list(samples.unbind())
    elif hasattr(samples, "tensors"):
        streams = list(samples.tensors)
    elif isinstance(samples, (tuple, list)):
        streams = list(samples)
    else:
        streams = []
    if not streams or not torch.is_tensor(streams[0]) or streams[0].ndim != 5:
        raise ValueError("Drift-Control AV 需要 MiniMax H3 AV latent")

    prefix_steps = int(prefix_steps)
    if prefix_steps < 1 or prefix_steps >= int(streams[0].shape[2]):
        raise ValueError("Drift-Control 前缀必须在新生成的视频 latent 步之前")

    patched = model.clone()
    options = getattr(patched, "model_options", None)
    if not isinstance(options, dict):
        raise ValueError("连接的 MODEL 没有 model_options 字典")
    if callable(options.get("denoise_mask_function")):
        raise ValueError("Drift-Control AV 不能与另一个动态去噪掩码补丁组合")
    if not callable(getattr(patched, "set_model_denoise_mask_function", None)):
        raise RuntimeError("Drift-Control AV 需要当前 ComfyUI 动态去噪掩码支持")
    if not callable(getattr(patched, "add_wrapper_with_key", None)):
        raise RuntimeError("Drift-Control AV 需要 ComfyUI apply-model 包装器")

    from comfy.patcher_extension import WrappersMP

    if len(streams) < 2 or not torch.is_tensor(streams[1]):
        raise ValueError("Drift-Control AV 需要视频和音频 latent 流")
    state = _DriftControlMaskState(
        tuple(streams[0].shape), tuple(streams[1].shape), sigmas, prefix_steps
    )
    patched.set_model_denoise_mask_function(state.denoise_mask_function)
    patched.add_wrapper_with_key(
        WrappersMP.APPLY_MODEL,
        _WRAPPER_KEY,
        state.apply_model_wrapper,
    )
    patched.model_options[_WRAPPER_KEY] = state
    return patched


# ---------------------------------------------------------------------------
# 原音锁定
# ---------------------------------------------------------------------------

def _decode_audio_interval(
    audio_path: str, start: float, duration: float, target_rate: int = 44100,
) -> dict | None:
    import av
    start = max(0.0, float(start))
    end = start + max(0.0, float(duration))
    chunks: list[np.ndarray] = []
    first_time: float | None = None
    with av.open(audio_path) as container:
        if not container.streams.audio:
            return None
        stream = container.streams.audio[0]
        seek_to = max(0.0, start - 1.0)
        if seek_to > 0:
            container.seek(int(seek_to * av.time_base), backward=True)
        layout = "stereo" if getattr(stream.codec_context, "channels", 1) > 1 else "mono"
        resampler = av.AudioResampler(format="fltp", layout=layout, rate=target_rate)
        stop_after = end + 1.0
        for frame in container.decode(stream):
            frame_time = float(frame.time) if frame.time is not None else seek_to
            if first_time is None:
                first_time = frame_time
            if frame_time > stop_after:
                break
            converted = resampler.resample(frame)
            if not isinstance(converted, list):
                converted = [converted]
            for out in converted:
                arr = out.to_ndarray()
                if arr.ndim == 1:
                    arr = arr[None, :]
                chunks.append(arr.astype(np.float32, copy=False))
        flushed = resampler.resample(None)
        if not isinstance(flushed, list):
            flushed = [flushed] if flushed is not None else []
        for out in flushed:
            arr = out.to_ndarray()
            if arr.ndim == 1:
                arr = arr[None, :]
            chunks.append(arr.astype(np.float32, copy=False))
    if not chunks:
        return None
    waveform = np.concatenate(chunks, axis=1)
    decoded_start = max(0.0, first_time or 0.0)
    begin = max(0, int(round((start - decoded_start) * target_rate)))
    finish = min(waveform.shape[1], int(round((end - decoded_start) * target_rate)))
    if finish <= begin:
        return None
    tensor = torch.from_numpy(np.ascontiguousarray(waveform[:, begin:finish])).unsqueeze(0)
    return {"waveform": tensor, "sample_rate": target_rate}


def _lock_audio_in_latent(
    target_latent: dict, audio_latent: dict,
) -> dict:
    target_samples = target_latent.get("samples") if isinstance(target_latent, dict) else None
    source_audio_samples = audio_latent.get("samples") if isinstance(audio_latent, dict) else None
    if target_samples is None or not getattr(target_samples, "is_nested", False):
        raise ValueError("锁定音频需要嵌套的 MiniMax H3 AV latent")
    streams = list(target_samples.unbind())
    if len(streams) != 2 or source_audio_samples is None or getattr(source_audio_samples, "is_nested", False):
        raise ValueError("锁定音频需要一个编码的音频 latent")
    video, target_audio = streams
    source_audio = source_audio_samples.to(device=target_audio.device, dtype=target_audio.dtype)
    if source_audio.ndim != target_audio.ndim or tuple(source_audio.shape[:-1]) != tuple(target_audio.shape[:-1]):
        raise ValueError(
            f"编码的锁定音频 {tuple(source_audio.shape)} 与 H3 目标音频 {tuple(target_audio.shape)} 不兼容"
        )
    if source_audio.shape[-1] < target_audio.shape[-1]:
        source_audio = torch.nn.functional.pad(
            source_audio, (0, int(target_audio.shape[-1] - source_audio.shape[-1]))
        )
    locked_audio = source_audio[..., :target_audio.shape[-1]].clone()

    existing_mask = target_latent.get("noise_mask")
    if existing_mask is not None and getattr(existing_mask, "is_nested", False):
        video_mask = existing_mask.unbind()[0]
    elif torch.is_tensor(existing_mask):
        video_mask = existing_mask
    else:
        video_mask = torch.ones(
            (video.shape[0], 1, video.shape[2], 1, 1),
            dtype=torch.float32, device=video.device,
        )
    audio_mask = torch.zeros(
        (target_audio.shape[0], 1, 1, target_audio.shape[-1]),
        dtype=torch.float32, device=target_audio.device,
    )
    output = dict(target_latent)
    output["samples"] = comfy.nested_tensor.NestedTensor((video, locked_audio))
    output["noise_mask"] = comfy.nested_tensor.NestedTensor((video_mask, audio_mask))
    return output


# ---------------------------------------------------------------------------
# 分段去重与合并
# ---------------------------------------------------------------------------

def _finalize_segment(
    sampled_latent: dict, images: torch.Tensor, audio: dict,
    iteration: int, overlap_frames: int, trim_audio_head: bool,
    accumulated_images: torch.Tensor | None = None,
) -> tuple[dict, torch.Tensor, dict]:
    trim_frames = 0 if int(iteration) <= 0 or int(overlap_frames) == 0 else _valid_guide_frames(int(overlap_frames))
    if images.shape[0] <= trim_frames:
        raise ValueError(f"此段只有 {images.shape[0]} 帧；无法移除 {trim_frames} 帧重叠")
    trimmed_images = images[trim_frames:].clone() if trim_frames else images
    if accumulated_images is not None:
        trimmed_images = torch.cat((accumulated_images, trimmed_images), dim=0)

    trimmed_audio = audio
    if audio is not None and bool(trim_audio_head):
        waveform = audio.get("waveform")
        sample_rate = int(audio.get("sample_rate", 0))
        if waveform is None or sample_rate <= 0:
            raise ValueError("audio 必须包含 waveform 和有效的 sample_rate")
        trim_samples = round((trim_frames / H3_FPS) * sample_rate)
        if waveform.shape[-1] <= trim_samples:
            raise ValueError("此段的音频太短，无法移除重叠")
        trimmed_audio = dict(audio)
        trimmed_audio["waveform"] = (
            waveform[..., trim_samples:].clone() if trim_samples else waveform
        )
    return sampled_latent, trimmed_images, trimmed_audio


def _trim_audio_tail(audio: dict, overlap_frames: int) -> dict:
    waveform = audio.get("waveform") if isinstance(audio, dict) else None
    sample_rate = int(audio.get("sample_rate", 0)) if isinstance(audio, dict) else 0
    if waveform is None or sample_rate <= 0:
        raise ValueError("audio 必须包含 waveform 和有效的 sample_rate")
    trim_samples = round((_valid_guide_frames(int(overlap_frames)) / H3_FPS) * sample_rate)
    if waveform.shape[-1] <= trim_samples:
        raise ValueError("累积音频太短，无法替换其重叠尾部")
    output = dict(audio)
    output["waveform"] = waveform[..., :-trim_samples].clone()
    return output


def _concat_audio(audio1: dict, audio2: dict) -> dict:
    w1 = audio1.get("waveform")
    w2 = audio2.get("waveform")
    sr1 = int(audio1.get("sample_rate", 0))
    sr2 = int(audio2.get("sample_rate", 0))
    if sr1 != sr2:
        raise ValueError(f"音频采样率不匹配：{sr1} vs {sr2}")
    if w1.shape[1] != w2.shape[1]:
        if w1.shape[1] == 1:
            w1 = w1.expand(-1, w2.shape[1], -1)
        elif w2.shape[1] == 1:
            w2 = w2.expand(-1, w1.shape[1], -1)
        else:
            raise ValueError(f"音频通道数不匹配：{w1.shape[1]} vs {w2.shape[1]}")
    concatenated = torch.cat((w1, w2), dim=-1)
    return {"waveform": concatenated, "sample_rate": sr1}


# ---------------------------------------------------------------------------
# 保存功能
# ---------------------------------------------------------------------------

def _save_animated_webp(
    images: torch.Tensor, filename_prefix: str, fps: float = H3_FPS,
    lossless: bool = False, quality: int = 90,
) -> str:
    from PIL import Image
    full_output_folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path(
        filename_prefix, folder_paths.get_output_directory(),
        images[0].shape[1], images[0].shape[0],
    )
    pil_images = []
    for img in images:
        arr = (img.clamp(0, 1).cpu().numpy() * 255).astype(np.uint8)
        while arr.ndim > 3:
            arr = arr[0]
        if arr.ndim == 2:
            arr = arr[:, :, None]
        pil_images.append(Image.fromarray(arr))
    file = f"{filename}_{counter:05}_.webp"
    filepath = os.path.join(full_output_folder, file)
    pil_images[0].save(
        filepath, save_all=True,
        duration=int(1000.0 / fps),
        append_images=pil_images[1:],
        lossless=lossless, quality=quality, method=4,
    )
    return filepath


def _save_latent(samples: dict, filename_prefix: str) -> str:
    full_output_folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path(
        filename_prefix, folder_paths.get_output_directory(),
    )
    file = f"{filename}_{counter:05}_.latent"
    filepath = os.path.join(full_output_folder, file)
    raw = samples["samples"]
    if hasattr(raw, "is_nested") and raw.is_nested:
        parts = raw.unbind() if hasattr(raw, "unbind") else raw.tensors
        output = {f"latent_tensor_{i}": t for i, t in enumerate(parts)}
        output["_is_nested"] = torch.tensor([len(parts)])
    else:
        output = {"latent_tensor": raw}
    output["latent_format_version_0"] = torch.tensor([])
    comfy.utils.save_torch_file(output, filepath)
    return filepath


# ---------------------------------------------------------------------------
# 采样
# ---------------------------------------------------------------------------

def _sample_segment(
    model, positive, latent: dict, sampler, sigmas, seed: int,
    denoise_mask=None,
) -> dict:
    samples_tensor = latent["samples"]
    noise = comfy.sample.prepare_noise(samples_tensor, seed)
    guider = Guider_Basic(model)
    guider.set_conds(positive)
    total_steps = sigmas.shape[-1] - 1
    callback = latent_preview.prepare_callback(model, total_steps)
    disable_pbar = not comfy.utils.PROGRESS_BAR_ENABLED
    samples = guider.sample(
        noise, samples_tensor, sampler, sigmas,
        denoise_mask=denoise_mask,
        callback=callback, disable_pbar=disable_pbar, seed=seed,
    )
    result = dict(latent)
    result["samples"] = samples.to(
        device=comfy.model_management.intermediate_device(),
        dtype=comfy.model_management.intermediate_dtype(),
    )
    return result


def _vae_decode_video(vae, latent: dict) -> torch.Tensor:
    samples = latent["samples"]
    if samples.is_nested:
        video_samples = samples.unbind()[0]
    else:
        video_samples = samples
    images = vae.decode(video_samples)
    if images.ndim == 5:
        images = images.reshape(-1, *images.shape[-3:])
    return images


def _vae_decode_audio(audio_vae, latent: dict) -> dict:
    samples = latent["samples"]
    if samples.is_nested:
        audio_samples = samples.unbind()[-1]
    else:
        audio_samples = samples
    audio = audio_vae.decode(audio_samples).movedim(-1, 1)
    std = torch.std(audio, dim=[1, 2], keepdim=True) * 5.0
    std[std < 1.0] = 1.0
    audio /= std
    vae_sample_rate = getattr(audio_vae, "audio_sample_rate_output",
                               getattr(audio_vae, "audio_sample_rate", 44100))
    return {"waveform": audio, "sample_rate": vae_sample_rate}


def _vae_encode_audio(audio_vae, audio: dict) -> dict:
    sample_rate = audio["sample_rate"]
    vae_sample_rate = getattr(audio_vae, "audio_sample_rate", 44100)
    if vae_sample_rate != sample_rate:
        import comfy.audio
        waveform = comfy.audio.resample(audio["waveform"], sample_rate, vae_sample_rate)
    else:
        waveform = audio["waveform"]
    t = audio_vae.encode(waveform.movedim(1, -1))
    return {"samples": t}


# ---------------------------------------------------------------------------
# 主节点
# ---------------------------------------------------------------------------

class QIBOH3LyricSegmentSampler(io.ComfyNode):
    """LRC 歌词时间轴驱动的 H3 分段视频生成，带原音锁定与分段保存。"""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="QIBOH3LyricSegmentSampler",
            display_name="QIBO H3 歌词分段采样",
            category=_CATEGORY,
            description=(
                "解析 LRC/SRT 字幕时间轴，自动按歌词行分段生成 H3 视频。"
                "段间使用 Drift-Control AV 保持画面连续，原音锁定保留歌曲原始音频。"
                "支持参考图作为角色形象锚点，每段自动保存视频和 latent，输出合并结果。"
            ),
            inputs=[
                io.Model.Input("model"),
                io.Clip.Input("clip"),
                io.Vae.Input("vae"),
                io.Vae.Input("audio_vae", display_name="音频VAE"),
                io.Sampler.Input("sampler"),
                io.Sigmas.Input("sigmas"),
                io.Int.Input(
                    "seed", default=0, min=0, max=0xFFFFFFFFFFFFFFFF,
                    control_after_generate=True,
                ),
                io.String.Input(
                    "subtitle_text", multiline=True,
                    display_name="字幕文本",
                    tooltip="LRC 或 SRT 格式字幕文本。LRC 用 [mm:ss.xx] 时间标记，SRT 用序号+时间戳格式。自动检测格式。",
                ),
                io.Audio.Input(
                    "reference_audio", optional=True,
                    display_name="参考音频",
                    tooltip="参考音频（整首歌曲），通过节点连线传入。优先使用，留空则用下方音频路径。",
                ),
                io.String.Input(
                    "audio_path",
                    display_name="音频路径",
                    tooltip="音频文件绝对路径（wav/mp3/flac 等）。当参考音频未连线时使用。",
                ),
                io.Image.Input(
                    "reference_image", optional=True,
                    display_name="参考图",
                    tooltip="参考图（角色形象），作为每段视频的首帧 keyframe 锚点。",
                ),
                io.Int.Input("width", default=832, min=32, max=16384, step=32,
                    display_name="宽度",
                    tooltip="视频宽度，必须是 32 的倍数（H3 patch_size 要求）。"),
                io.Int.Input("height", default=480, min=32, max=16384, step=32,
                    display_name="高度",
                    tooltip="视频高度，必须是 32 的倍数（H3 patch_size 要求）。"),
                io.Int.Input(
                    "overlap_frames", default=22, min=1, max=362,
                    display_name="重叠帧数",
                    tooltip="段间重叠帧数，自动对齐到 H3 的 5+17*n 规则。",
                ),
                io.Boolean.Input("continue_audio_latent", default=True,
                    display_name="音频连续过渡"),
                io.Boolean.Input(
                    "lip_sync", default=False,
                    display_name="对口型模式",
                    tooltip="对口型模式：音频作为驱动条件注入 conditioning，模型根据音频内容生成对应嘴型动作。关闭时为原音锁定模式（保留原始音频不变）。",
                ),
                io.String.Input(
                    "lip_sync_prompt", default="",
                    display_name="对口型提示词",
                    tooltip="对口型模式额外提示词，自动拼接到每段歌词前。留空则使用默认描述。",
                ),
                io.Boolean.Input(
                    "save_segments", default=True,
                    display_name="保存分段视频",
                    tooltip="每段保存为单独的视频文件(webp)和 latent 文件(.pt)。",
                ),
                io.Boolean.Input(
                    "save_latents", default=True,
                    display_name="保存分段Latent",
                    tooltip="每段 latent 保存到 output 目录的 .pt 文件。",
                ),
                io.String.Input(
                    "segment_filename_prefix", default="lyric_segments",
                    display_name="分段文件名前缀",
                ),
            ],
            outputs=[
                io.Latent.Output(display_name="最终Latent"),
                io.Image.Output(display_name="合并帧"),
                io.Audio.Output(display_name="合并音频"),
                io.String.Output(display_name="状态信息"),
            ],
        )

    @classmethod
    def execute(
        cls, model, clip, vae, audio_vae, sampler, sigmas, seed,
        subtitle_text, reference_audio=None, audio_path="", reference_image=None,
        width=832, height=480, overlap_frames=22,
        continue_audio_latent=True, lip_sync=False, lip_sync_prompt="",
        save_segments=True, save_latents=True,
        segment_filename_prefix="lyric_segments",
    ):
        if width % 32 != 0 or height % 32 != 0:
            raise ValueError(
                f"width({width}) 和 height({height}) 必须是 32 的倍数（H3 patch_size=2 × VAE 下采样 16 = 32）"
            )

        has_ref_audio = reference_audio is not None
        has_path_audio = bool(audio_path and os.path.isfile(audio_path))
        has_audio_input = has_ref_audio or has_path_audio
        lip_sync_mode = bool(lip_sync) and has_audio_input
        lock_audio_mode = has_audio_input and not lip_sync_mode
        soft_audio = bool(continue_audio_latent) and not has_audio_input

        img_map, ref_map = _parse_segment_images(subtitle_text)

        segments = _build_segments_from_subtitle(
            subtitle_text, audio_path, overlap_frames, width, height,
            reference_audio=reference_audio if has_ref_audio else None,
            img_map=img_map, ref_map=ref_map,
        )

        steps = _drift_control_step_count(sigmas)
        if steps < 1:
            raise ValueError("Drift-Control AV 需要至少一个采样步的 sigma 调度")

        previous_latent = None
        previous_images = None
        merged_images = None
        merged_audio = None
        last_sampled = None

        for index, segment in enumerate(segments):
            number = segment["index"]
            seg_overlap = segment["overlap_frames"]

            seg_prompt = segment["lyric"]
            if lip_sync_mode:
                lip_desc = lip_sync_prompt.strip() if lip_sync_prompt.strip() else "人物对口型唱歌，嘴型与音频内容同步"
                seg_prompt = f"{lip_desc}。{seg_prompt}"

            audio_interval = None
            if has_audio_input:
                if has_ref_audio:
                    audio_interval = _audio_dict_interval(
                        reference_audio, segment["start_time"], segment["actual_duration"],
                    )
                    if audio_interval is None:
                        raise ValueError(f"无法从参考音频截取段 {number} 的音频区间")
                else:
                    audio_interval = _decode_audio_interval(
                        audio_path, segment["start_time"], segment["actual_duration"],
                    )
                    if audio_interval is None:
                        raise ValueError(f"无法从 {audio_path} 解码段 {number} 的音频区间")

            seg_image = None
            seg_ref_image = None
            if segment.get("image_file"):
                seg_image = _load_segment_image(segment["image_file"])
            if segment.get("ref_file"):
                seg_ref_image = _load_segment_image(segment["ref_file"])

            if lip_sync_mode:
                conditioning, target_latent = _create_conditioning(
                    clip, vae, seg_prompt, width, height, segment["frame_count"],
                    reference_image=reference_image,
                    segment_image=seg_image,
                    segment_ref_image=seg_ref_image,
                    audio_vae=audio_vae, audio_interval=audio_interval,
                )
            else:
                conditioning, target_latent = _create_conditioning(
                    clip, vae, seg_prompt, width, height, segment["frame_count"],
                    reference_image=reference_image,
                    segment_image=seg_image,
                    segment_ref_image=seg_ref_image,
                )

            sampling_latent = target_latent
            sampling_model = model
            denoise_mask = None

            if index > 0 and seg_overlap > 0:
                if previous_latent is None:
                    raise ValueError(f"段 {number} 需要前一段的 sampled latent")
                if seg_overlap == 1:
                    if previous_images is None:
                        raise ValueError("1帧重叠需要前一段的最终图像")
                    guide_image = previous_images[-1:].clone()
                    guide_frames_resized = h3_core._resize(guide_image, width, height, "center")
                    guide_latent = vae.encode(guide_frames_resized)
                    keyframe = {"resolved_frame_index": 0, "latent": guide_latent}
                    keyframes = list(conditioning[0][1].get("minimax_keyframes", []))
                    keyframes = [kf for kf in keyframes if kf.get("resolved_frame_index") != 0]
                    keyframes.append(keyframe)
                    conditioning = node_helpers.conditioning_set_values(
                        conditioning, {"minimax_keyframes": keyframes}
                    )
                else:
                    audio_overlap = soft_audio or lip_sync_mode
                    masked_target, details = _apply_linear_temporal_noise_mask(
                        target_latent=target_latent,
                        source_latent=previous_latent,
                        guide_frames=seg_overlap,
                        include_audio=audio_overlap,
                        audio_soft_release=audio_overlap,
                    )
                    sampling_latent = masked_target
                    denoise_mask = masked_target.get("noise_mask")
                    sampling_model = _install_drift_control_av_model(
                        model, masked_target, sigmas,
                        prefix_steps=details["video_tokens"],
                    )
                    seg_overlap = details["frames"]

            if lock_audio_mode:
                audio_latent = _vae_encode_audio(audio_vae, audio_interval)

                ref_audio_t = audio_latent["samples"].shape[-1]
                audio_ref_block = {
                    "kind": "audio",
                    "ref_audio_t": ref_audio_t,
                    "audio_latent": audio_latent["samples"],
                }
                existing_refs = conditioning[0][1].get("minimax_refs", [])
                conditioning = node_helpers.conditioning_set_values(
                    conditioning, {"minimax_refs": list(existing_refs) + [audio_ref_block]}
                )

                sampling_latent = _lock_audio_in_latent(sampling_latent, audio_latent)
                denoise_mask = sampling_latent.get("noise_mask")

            sampled = _sample_segment(
                sampling_model, conditioning, sampling_latent,
                sampler, sigmas, int(seed), denoise_mask=denoise_mask,
            )

            images = _vae_decode_video(vae, sampled)
            audio = _vae_decode_audio(audio_vae, sampled)

            if save_segments:
                _save_animated_webp(
                    images,
                    f"{segment_filename_prefix}/segment_{number:02d}",
                    fps=H3_FPS, lossless=False, quality=90,

                )

            if save_latents:
                _save_latent(
                    sampled,
                    f"{segment_filename_prefix}/latent_{number:02d}",
                )

            _, trimmed_images, trimmed_audio = _finalize_segment(
                sampled, images, audio, index, seg_overlap,
                trim_audio_head=not soft_audio,
                accumulated_images=merged_images,
            )

            if merged_images is None:
                merged_images = trimmed_images
                merged_audio = trimmed_audio
            else:
                if soft_audio and seg_overlap > 0:
                    merged_audio = _trim_audio_tail(merged_audio, seg_overlap)
                merged_audio = _concat_audio(merged_audio, trimmed_audio)
                merged_images = trimmed_images

            previous_latent = sampled
            previous_images = images
            last_sampled = sampled

        target_output_frames = sum(seg["frame_count"] for seg in segments)
        for index in range(1, len(segments)):
            target_output_frames -= segments[index]["overlap_frames"]

        if int(merged_images.shape[0]) > target_output_frames:
            merged_images = merged_images[:target_output_frames].clone()
            waveform = merged_audio.get("waveform")
            sample_rate = int(merged_audio.get("sample_rate", 0))
            if waveform is not None and sample_rate > 0:
                output_samples = round((target_output_frames / H3_FPS) * sample_rate)
                if waveform.shape[-1] > output_samples:
                    merged_audio = dict(merged_audio)
                    merged_audio["waveform"] = waveform[..., :output_samples].clone()

        if lock_audio_mode:
            if has_ref_audio:
                full_audio = _audio_dict_interval(
                    reference_audio, 0.0, target_output_frames / H3_FPS,
                )
            else:
                full_audio = _decode_audio_interval(
                    audio_path, 0.0, target_output_frames / H3_FPS,
                )
            if full_audio is not None:
                merged_audio = full_audio

        status_parts = [
            f"解析 {len(segments)} 段歌词",
            f"重叠 {_valid_guide_frames(int(overlap_frames))} 帧",
            f"种子 {int(seed)}",
        ]
        if lock_audio_mode:
            status_parts.append("原音锁定")
        if lip_sync_mode:
            status_parts.append("对口型生成")
        if save_segments:
            status_parts.append("分段视频已保存")
        if save_latents:
            status_parts.append("分段 latent 已保存")

        if save_segments or save_latents:
            output_dir = Path(folder_paths.get_output_directory()) / segment_filename_prefix
            output_dir.mkdir(parents=True, exist_ok=True)
            manifest_entries = []
            for seg in segments:
                entry = {
                    "segment": seg["index"],
                    "lyric": seg["lyric"],
                    "start_time": seg["start_time"],
                    "end_time": seg["end_time"],
                    "frame_count": seg["frame_count"],
                    "overlap_frames": seg["overlap_frames"],
                }
                if save_segments:
                    entry["video_file"] = f"segment_{seg['index']:02d}_00000-.webp"
                if save_latents:
                    entry["latent_file"] = f"latent_{seg['index']:02d}_00000_.latent"
                manifest_entries.append(entry)
            manifest_path = output_dir / "manifest.json"
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump(manifest_entries, f, ensure_ascii=False, indent=2)
            status_parts.append(f"manifest.json 已写入 {output_dir}")

        status = "；".join(status_parts) + "。"

        return io.NodeOutput(
            last_sampled, merged_images, merged_audio, status,
        )


NODE_CLASS_MAPPINGS["QIBOH3LyricSegmentSampler"] = QIBOH3LyricSegmentSampler
NODE_DISPLAY_NAME_MAPPINGS["QIBOH3LyricSegmentSampler"] = "QIBO H3 歌词分段采样"