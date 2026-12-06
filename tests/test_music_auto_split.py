# -*- coding: utf-8 -*-
"""QIBO 音乐自动分段节点自校验脚本"""
import sys, os, types, wave, struct, re, json

# mock folder_paths（不在 ComfyUI 环境内运行）
mock_fp = types.ModuleType("folder_paths")
mock_fp.get_input_directory = lambda: os.path.dirname(os.path.abspath(__file__))
mock_fp.get_annotated_filepath = lambda name: os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
sys.modules["folder_paths"] = mock_fp

NODE_PATH = r"C:\gemma\qibo\ComfyUI\custom_nodes\ComfyUI-qibo\qibo_music_auto_split_node.py"

import importlib.util
spec = importlib.util.spec_from_file_location("qibo_music_auto_split_node", NODE_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

ok = True
def check(name, cond, detail=""):
    global ok
    print(("PASS" if cond else "FAIL"), name, detail)
    if not cond:
        ok = False

# 1. 帧数对齐：10s*24=240 → 243 (5+17*14)
check("align(240)==243", mod._align_frame_count(240) == 243, mod._align_frame_count(240))
check("align(5)==5", mod._align_frame_count(5) == 5)
check("align(6)==22", mod._align_frame_count(6) == 22)

# 2. LRC 时间格式
check("lrc(0)==00:00.00", mod._format_lrc_time(0) == "00:00.00")
check("lrc(75.123)==01:15.12", mod._format_lrc_time(75.123) == "01:15.12")
check("lrc(600)==10:00.00", mod._format_lrc_time(600) == "10:00.00")

# 3. 造一个 35 秒的 wav
wav_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_test_music.wav")
sr = 44100
with wave.open(wav_path, "wb") as wf:
    wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr)
    frames = b"\x00\x00" * (sr * 35)
    wf.writeframes(frames)

dur = mod._get_audio_duration(wav_path)
check("duration==35", abs(dur - 35.0) < 0.1, dur)

node = mod.QIBOMusicAutoSplitNode()

# 4. 整首拆分：35s / 10.125s → 4 段（最后一段 4.6s 也保留，采样器会向上对齐帧数）
sub, ap, status = node.run("", wav_path, 10, 0, 0, "画面 {n}/{total}")
print("subtitle_text:\n" + sub)
print("status:", status)
lines = sub.splitlines()
check("4 段", len(lines) == 4, len(lines))
ts = [float(m.group(1)) * 60 + float(m.group(2)) for m in
      (re.match(r"\[(\d+):([\d.]+)\](.*)", l) for l in lines)]
check("时间戳递增", ts == sorted(ts) and ts[0] == 0.0, ts)
seg_dur = 243 / 24
check("间隔=10.125s", all(abs(ts[i+1] - ts[i] - seg_dur) < 0.02 for i in range(len(ts) - 1)), seg_dur)
check("音频路径透传", ap == wav_path)

# 5. 与采样节点的 LRC 解析器互通验证（仅提取 _parse_lrc 纯函数，不依赖 torch）
sampler_src = open(r"C:\gemma\qibo\ComfyUI\custom_nodes\ComfyUI-qibo\qibo_h3_lyric_segment_sampler.py", encoding="utf-8").read()
start = sampler_src.index("def _parse_lrc")
end = sampler_src.index("def _parse_srt")
ns = {"re": re}
exec(compile(sampler_src[start:end], "<parse_lrc>", "exec"), ns)
parsed = ns["_parse_lrc"](sub)
check("采样器 LRC 解析段数一致", len(parsed) == len(lines), len(parsed))
check("采样器解析时间戳一致",
      all(abs(p["time"] - ts[i]) < 0.02 for i, p in enumerate(parsed)),
      [p["time"] for p in parsed])
check("采样器解析到提示词文本", parsed[0]["text"] == "画面 01/4", parsed[0]["text"])

# 6. max_segments 限制
sub2, _, st2 = node.run("", wav_path, 10, 0, 2, "a")
check("max_segments=2 → 2 段", len(sub2.splitlines()) == 2, st2)

# 7. start_seconds 跳过片头
sub3, _, st3 = node.run("", wav_path, 10, 5, 0, "b")
first_ts = re.match(r"\[(\d+):([\d.]+)\]", sub3.splitlines()[0])
t0 = float(first_ts.group(1)) * 60 + float(first_ts.group(2))
check("start=5s 首段时间戳=5", t0 == 5.0, t0)

# 8. 多行 prompt 循环 + {index}/{n}/{total}
sub4, _, _ = node.run("", wav_path, 10, 0, 3, "甲\n乙")
texts = [l.split("]", 1)[1] for l in sub4.splitlines()]
check("prompt 循环", texts == ["甲", "乙", "甲"], texts)

# 9. 错误路径
try:
    node.run("", r"C:\not\exist.wav", 10, 0, 0, "")
    check("不存在路径报错", False)
except ValueError as e:
    check("不存在路径报错", True, str(e)[:40])

os.remove(wav_path)
print("\n=== RESULT:", "ALL PASS" if ok else "HAS FAILURES")
sys.exit(0 if ok else 1)
