"""QIBO 音乐自动分段节点。

输入一首音乐（音频文件），自动按目标时长（默认 10 秒）把整首歌切分为连续分段，
生成 LRC 时间轴文本，直接接入 QIBOH3LyricSegmentSampler（QIBO H3 歌词分段采样）
驱动整首歌的分段视频生成。

特性：
  - 每段时长自动对齐 H3 的 5+17*n 帧规则（24fps），保证段间无缝衔接
  - 支持跳过片头（start_seconds）、限制段数（max_segments，0=整首全拆）
  - 每段画面提示词：prompt 多行时按段循环使用；支持 {index}/{n}/{total} 占位符
  - 读取音频时长优先 PyAV，wav 回退标准库 wave
  - 支持每段独立图片和参考图：images/ref_images 输入 IMAGE batch，按段顺序对应
    图片路径写入扩展 LRC 格式（@@img:N=filename / @@ref:N=filename），
    QIBOH3LyricSegmentSampler 解析后为每段使用对应图片
  - segment_config（JSON）：前端分段编辑器写入的每段提示词+图片文件名，
    优先于 prompt/images/ref_images 使用
"""

from __future__ import annotations

import json
import os
import wave

import folder_paths
import torch

try:
    from server import PromptServer
    from aiohttp import web
    _SERVER_AVAILABLE = True
except ImportError:
    _SERVER_AVAILABLE = False
    PromptServer = None
    web = None

_H3_FPS = 24
_AUDIO_EXTS = (".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma")
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff")


def _align_frame_count(n: int) -> int:
    while n % 17 != 5:
        n += 1
    return n


def _list_input_audio_files() -> list[str]:
    files = set()
    try:
        input_dir = folder_paths.get_input_directory()
        if os.path.isdir(input_dir):
            for name in os.listdir(input_dir):
                if name.lower().endswith(_AUDIO_EXTS):
                    files.add(name)
    except Exception:
        pass
    return sorted(files)


def _list_input_image_files() -> list[str]:
    files = set()
    try:
        input_dir = folder_paths.get_input_directory()
        if os.path.isdir(input_dir):
            for name in os.listdir(input_dir):
                if name.lower().endswith(_IMAGE_EXTS):
                    files.add(name)
    except Exception:
        pass
    return sorted(files)


def _get_audio_duration(audio_path: str) -> float | None:
    if not audio_path or not os.path.isfile(audio_path):
        return None
    try:
        import av
        with av.open(audio_path) as container:
            for stream_type in ("audio", "video"):
                streams = getattr(container.streams, stream_type, None)
                if streams:
                    stream = streams[0]
                    if stream.duration is not None and stream.time_base:
                        return float(stream.duration * stream.time_base)
    except Exception:
        pass
    try:
        with wave.open(audio_path, "rb") as wf:
            return wf.getnframes() / float(wf.getframerate() or 1)
    except Exception:
        pass
    return None


def _format_lrc_time(seconds: float) -> str:
    total = max(0.0, float(seconds))
    minutes = int(total // 60)
    secs = total - minutes * 60
    return f"{minutes:02d}:{secs:05.2f}"


def _resolve_audio_path(audio_file: str, audio_path: str) -> tuple[str | None, str]:
    audio_path = (audio_path or "").strip()
    if audio_path:
        if os.path.isfile(audio_path):
            return audio_path, ""
        return None, f"audio_path 指定的文件不存在：{audio_path}"
    if audio_file:
        full = folder_paths.get_annotated_filepath(audio_file)
        if os.path.isfile(full):
            return full, ""
        return None, f"输入目录中找不到音频文件：{audio_file}"
    return None, "请选择 audio_file 或填写 audio_path"


def _pick_prompt(raw_prompt: str, index: int, total: int) -> str:
    lines = [line.strip() for line in (raw_prompt or "").splitlines() if line.strip()]
    if not lines:
        return f"音乐场景，第 {index} 段画面"
    text = lines[(index - 1) % len(lines)]
    return (
        text.replace("{index}", str(index))
        .replace("{n}", f"{index:02d}")
        .replace("{total}", str(total))
    )


def _save_segment_images(images: torch.Tensor, prefix: str) -> list[str]:
    if images is None:
        return []
    from PIL import Image
    import numpy as np

    input_dir = folder_paths.get_input_directory()
    os.makedirs(input_dir, exist_ok=True)
    names = []
    batch = images if images.ndim == 4 else images.unsqueeze(0)
    for i in range(batch.shape[0]):
        img_np = (batch[i].clamp(0, 1).cpu().numpy() * 255).astype(np.uint8)
        filename = f"{prefix}_{i + 1:03d}.png"
        filepath = os.path.join(input_dir, filename)
        Image.fromarray(img_np).save(filepath)
        names.append(filename)
    return names


def _compute_segments(duration: float, segment_seconds: int, start_seconds: int, max_segments: int) -> list[dict]:
    segment_seconds = max(5.0, float(segment_seconds))
    start_seconds = max(0.0, float(start_seconds))
    max_segments = max(0, int(max_segments))

    frames = _align_frame_count(max(5, round(segment_seconds * _H3_FPS)))
    seg_duration = frames / _H3_FPS

    if start_seconds >= duration:
        return []

    est_count = max(1, int((duration - start_seconds) // seg_duration))
    if (duration - start_seconds) % seg_duration > 0.5:
        est_count += 1
    if max_segments > 0:
        est_count = min(est_count, max_segments)

    segments = []
    t = start_seconds
    index = 1
    while t < duration - 0.25:
        end_t = min(t + seg_duration, duration)
        segments.append({
            "index": index,
            "start": round(t, 2),
            "end": round(end_t, 2),
            "start_label": _format_lrc_time(t),
            "end_label": _format_lrc_time(end_t),
            "frames": frames,
        })
        index += 1
        if max_segments > 0 and index > max_segments:
            break
        t += seg_duration

    return segments


def _parse_segment_config(raw: str) -> list[dict] | None:
    if not raw or not raw.strip():
        return None
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return data
    except (json.JSONDecodeError, TypeError):
        pass
    return None


class QIBOMusicAutoSplitNode:
    """输入一首音乐，自动按 ~10 秒切段生成 LRC 时间轴，供 H3 歌词分段采样使用。"""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "audio_file": (cls._audio_choices(),),
                "audio_path": ("STRING", {
                    "default": "",
                    "tooltip": "手动填写音频绝对路径（wav/mp3/flac 等）；填了则优先使用，留空用上面下拉框",
                }),
                "segment_seconds": ("INT", {
                    "default": 10, "min": 5, "max": 60, "step": 1,
                    "tooltip": "每段目标时长（秒）。实际时长会对齐 H3 的 5+17*n 帧规则（24fps），如 10 秒 → 243 帧 ≈ 10.13 秒",
                }),
                "start_seconds": ("INT", {
                    "default": 0, "min": 0, "max": 36000, "step": 1,
                    "tooltip": "跳过片头秒数，从该时间点开始切段",
                }),
                "max_segments": ("INT", {
                    "default": 0, "min": 0, "max": 999, "step": 1,
                    "tooltip": "最多生成多少段，0 = 整首歌全部分段",
                }),
                "prompt": ("STRING", {
                    "multiline": True,
                    "default": "",
                    "tooltip": "每段视频的画面提示词。多行时按段循环使用；支持占位符 {index} {n} {total}",
                }),
            },
            "optional": {
                "images": ("IMAGE", {
                    "tooltip": "每段画面图片（IMAGE batch），按段顺序对应。第 N 张图作为第 N 段的首帧 keyframe",
                }),
                "ref_images": ("IMAGE", {
                    "tooltip": "每段参考图（IMAGE batch），按段顺序对应。第 N 张图作为第 N 段的角色形象参考",
                }),
                "segment_config": ("STRING", {
                    "multiline": True,
                    "default": "",
                    "tooltip": "前端分段编辑器生成的 JSON，每段含 prompt/image/ref_image。优先于 prompt/images/ref_images",
                }),
            },
        }

    @classmethod
    def _audio_choices(cls):
        files = _list_input_audio_files()
        return files if files else ["（输入目录暂无音频，请直接填 audio_path）"]

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("subtitle_text", "audio_path", "status")
    FUNCTION = "run"
    CATEGORY = "QIBO/H3"

    def run(self, audio_file, audio_path, segment_seconds, start_seconds, max_segments, prompt, images=None, ref_images=None, segment_config=""):
        path, err = _resolve_audio_path(audio_file, audio_path)
        if path is None:
            raise ValueError(err)

        duration = _get_audio_duration(path)
        if duration is None or duration <= 0:
            raise ValueError(f"无法读取音频时长：{path}（请确认文件为有效音频）")

        segment_seconds = max(5.0, float(segment_seconds))
        start_seconds = max(0.0, float(start_seconds))
        max_segments = max(0, int(max_segments))

        frames = _align_frame_count(max(5, round(segment_seconds * _H3_FPS)))
        seg_duration = frames / _H3_FPS

        if start_seconds >= duration:
            raise ValueError(
                f"start_seconds({start_seconds:.0f}s) 超过音频总时长({duration:.1f}s)"
            )
        est_count = max(1, int((duration - start_seconds) // seg_duration))
        if (duration - start_seconds) % seg_duration > 0.5:
            est_count += 1
        if max_segments > 0:
            est_count = min(est_count, max_segments)

        seg_cfg = _parse_segment_config(segment_config)

        entries = []
        t = start_seconds
        index = 1
        while t < duration - 0.25:
            if seg_cfg and index <= len(seg_cfg):
                cfg_item = seg_cfg[index - 1] if isinstance(seg_cfg[index - 1], dict) else {}
                text = cfg_item.get("prompt", "") or _pick_prompt(prompt, index, est_count)
            else:
                text = _pick_prompt(prompt, index, est_count)
            entries.append((t, text))
            index += 1
            if max_segments > 0 and index > max_segments:
                break
            t += seg_duration

        lrc_lines = [f"[{_format_lrc_time(st)}]{text}" for st, text in entries]

        img_names = []
        ref_names = []
        if images is not None:
            img_names = _save_segment_images(images, "qibo_seg_img")
        if ref_images is not None:
            ref_names = _save_segment_images(ref_images, "qibo_seg_ref")

        input_dir = folder_paths.get_input_directory()
        for i, (st, text) in enumerate(entries):
            seg_num = i + 1

            img_file = ""
            ref_file = ""

            if seg_cfg and seg_num <= len(seg_cfg):
                cfg_item = seg_cfg[seg_num - 1] if isinstance(seg_cfg[seg_num - 1], dict) else {}
                img_file = cfg_item.get("image", "") or ""
                ref_file = cfg_item.get("ref_image", "") or ""

            if not img_file and seg_num <= len(img_names):
                img_file = img_names[seg_num - 1]
            if not ref_file and seg_num <= len(ref_names):
                ref_file = ref_names[seg_num - 1]

            if img_file:
                full_path = os.path.join(input_dir, img_file)
                if os.path.isfile(full_path):
                    lrc_lines.append(f"@@img:{seg_num}={img_file}")
            if ref_file:
                full_path = os.path.join(input_dir, ref_file)
                if os.path.isfile(full_path):
                    lrc_lines.append(f"@@ref:{seg_num}={ref_file}")

        subtitle_text = "\n".join(lrc_lines)

        last_covered = entries[-1][0] + seg_duration
        status_parts = [
            f"音频 {duration:.1f} 秒，从 {start_seconds:.0f}s 开始切分："
            f"共 {len(entries)} 段 × {seg_duration:.2f}s（{frames} 帧/段，H3 5+17n 对齐），"
            f"覆盖至 {min(last_covered, duration):.1f}s"
        ]
        if seg_cfg:
            cfg_img_count = sum(1 for item in seg_cfg if isinstance(item, dict) and item.get("image"))
            cfg_ref_count = sum(1 for item in seg_cfg if isinstance(item, dict) and item.get("ref_image"))
            if cfg_img_count:
                status_parts.append(f"段配置画面图 {cfg_img_count} 张")
            if cfg_ref_count:
                status_parts.append(f"段配置参考图 {cfg_ref_count} 张")
        if img_names:
            status_parts.append(f"batch 画面图片 {len(img_names)} 张")
        if ref_names:
            status_parts.append(f"batch 参考图 {len(ref_names)} 张")

        return (subtitle_text, path, "；".join(status_parts))


def register_server_routes():
    if not _SERVER_AVAILABLE:
        return
    routes = PromptServer.instance.routes

    @routes.get("/qibo/music_audio_list")
    async def music_audio_list(request):
        files = _list_input_audio_files()
        return web.json_response({"files": files})

    @routes.get("/qibo/music_segments")
    async def music_segments(request):
        audio_file = request.query.get("audio_file", "")
        audio_path = request.query.get("audio_path", "")
        segment_seconds = int(request.query.get("segment_seconds", "10"))
        start_seconds = int(request.query.get("start_seconds", "0"))
        max_segments = int(request.query.get("max_segments", "0"))

        path, err = _resolve_audio_path(audio_file, audio_path)
        if path is None:
            return web.json_response({"error": err}, status=400)

        duration = _get_audio_duration(path)
        if duration is None or duration <= 0:
            return web.json_response({"error": f"无法读取音频时长：{path}"}, status=400)

        segments = _compute_segments(duration, segment_seconds, start_seconds, max_segments)
        return web.json_response({
            "duration": round(duration, 2),
            "segments": segments,
            "count": len(segments),
        })

    @routes.get("/qibo/input_image_list")
    async def input_image_list(request):
        files = _list_input_image_files()
        return web.json_response({"files": files})


register_server_routes()


NODE_CLASS_MAPPINGS = {
    "QIBOMusicAutoSplitNode": QIBOMusicAutoSplitNode,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "QIBOMusicAutoSplitNode": "QIBO 音乐自动分段",
}
