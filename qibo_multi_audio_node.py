import json
import os

import folder_paths
import torchaudio

MAX_AUDIOS = 8


class QIBOMultiAudioLoader:
    """多音频载入节点：多路 AUDIO 输出，按顺序喂给下游节点。

    支持最多 8 路音频，每路可独立设置裁剪区间 [start, end]（秒）。
    空槽位返回 None，避免把无效音频送进下游模型。
    """

    def __init__(self):
        self.output_dir = folder_paths.get_input_directory()

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "audio_files": ("STRING", {"default": "[]", "multiline": False}),
                "trims": ("STRING", {"default": "[]", "multiline": False}),
                "auto_link": (["自动", "关闭"], {"default": "自动"}),
            },
        }

    RETURN_TYPES = tuple(["AUDIO"] * MAX_AUDIOS)
    RETURN_NAMES = tuple([f"audio_{i + 1}" for i in range(MAX_AUDIOS)])
    RETURN_TYPES_AND_NAMES = tuple(zip(RETURN_TYPES, RETURN_NAMES))
    FUNCTION = "load_audios"
    CATEGORY = "QIBO_API"

    def _parse_files(self, audio_files):
        if isinstance(audio_files, (list, tuple)):
            raw = list(audio_files)
        else:
            try:
                raw = json.loads(audio_files or "[]")
            except Exception:
                raw = []
            if not isinstance(raw, list):
                raw = []
        return [f for f in raw if isinstance(f, str) and f.strip()][:MAX_AUDIOS]

    @staticmethod
    def _norm_segment(start, end):
        try:
            s = float(start or 0.0)
        except Exception:
            s = 0.0
        if s < 0:
            s = 0.0
        e = None if end is None else end
        if e is not None:
            try:
                e = float(e)
            except Exception:
                e = None
        if e is not None and e <= s:
            e = None
        if s <= 0 and e is None:
            return None
        return (s, e)

    def _parse_trims(self, trims, files):
        if isinstance(trims, (list, tuple)):
            raw = list(trims)
        else:
            try:
                raw = json.loads(trims or "[]")
            except Exception:
                raw = []
            if not isinstance(raw, list):
                raw = []

        n = len(files)
        out = [None] * n

        by_name = {}
        for it in raw:
            if isinstance(it, dict) and isinstance(it.get("n"), str) and it.get("n"):
                seg = self._norm_segment(it.get("s"), it.get("e"))
                if seg is not None:
                    by_name[it["n"]] = seg
        if by_name:
            for i, f in enumerate(files):
                if f in by_name:
                    out[i] = by_name[f]
            return out

        for i, it in enumerate(raw[:n]):
            if it is None:
                continue
            if isinstance(it, dict):
                out[i] = self._norm_segment(it.get("s"), it.get("e"))
            elif isinstance(it, (list, tuple)) and len(it) >= 1:
                out[i] = self._norm_segment(it[0], it[1] if len(it) > 1 else None)
        return out

    def _load_one(self, rel_path, trim=None):
        rel = rel_path.replace("\\", "/").lstrip("/")
        path = os.path.abspath(os.path.join(self.output_dir, rel))
        root = os.path.abspath(self.output_dir)
        if os.path.commonpath([root, path]) != root:
            raise ValueError(f"非法路径: {rel_path}")
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        waveform, sample_rate = torchaudio.load(path)

        if trim:
            start, end = trim
            total = waveform.shape[-1]
            i0 = max(0, min(total - 1, int(round(start * sample_rate))))
            i1 = total if end is None else max(i0 + 1, min(total, int(round(end * sample_rate))))
            waveform = waveform[..., i0:i1]

        return {"waveform": waveform.unsqueeze(0), "sample_rate": sample_rate}

    def load_audios(self, audio_files, trims="[]", auto_link="自动"):
        files = self._parse_files(audio_files)
        trim_list = self._parse_trims(trims, files)
        results = []
        for i in range(MAX_AUDIOS):
            if i < len(files):
                try:
                    seg = trim_list[i] if i < len(trim_list) else None
                    results.append(self._load_one(files[i], seg))
                except Exception as e:
                    print(f"[QIBOMultiAudioLoader] 读取失败 {files[i]}: {e}")
                    results.append(None)
            else:
                results.append(None)
        return tuple(results)


NODE_CLASS_MAPPINGS = {
    "QIBOMultiAudioLoader": QIBOMultiAudioLoader,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "QIBOMultiAudioLoader": "QIBO 多音频载入",
}