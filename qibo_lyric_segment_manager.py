"""QIBO 歌词分段视频管理节点。

列举 QIBOH3LyricSegmentSampler 生成的分段视频目录（output/<prefix>/segment_XX.webp），
前端按目录分组显示，支持全选/全不选、勾选删除、合并选中分段为整段视频。

后端路由：
- GET  /qibo/lyric_seg/list    列举所有分段目录与 webp 文件
- POST /qibo/lyric_seg/delete  删除选中的分段文件（webp + latent）
- POST /qibo/lyric_seg/concat  ffmpeg 合并选中 webp 为一个视频
"""

import os
import time
import shutil
import subprocess
import uuid
import json

try:
    import folder_paths
except Exception:
    folder_paths = None

try:
    from server import PromptServer
    from aiohttp import web
    _SERVER_OK = True
except Exception:
    _SERVER_OK = False
    PromptServer = None
    web = None


def _output_dir():
    if folder_paths:
        try:
            return folder_paths.get_output_directory()
        except Exception:
            pass
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "output"))


def _ffmpeg_path():
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    return None


def _is_safe_name(name):
    if not name:
        return False
    if os.sep in name or "/" in name or "\\" in name or name in (".", ".."):
        return False
    return True


def _list_lyric_dirs():
    out_dir = _output_dir()
    dirs = []
    if not os.path.isdir(out_dir):
        return dirs
    for name in os.listdir(out_dir):
        fp = os.path.join(out_dir, name)
        if not os.path.isdir(fp):
            continue
        has_webp = any(fn.lower().endswith(".webp") for fn in os.listdir(fp))
        if not has_webp:
            continue
        files = []
        for fn in os.listdir(fp):
            if not fn.lower().endswith(".webp"):
                continue
            full = os.path.join(fp, fn)
            if not os.path.isfile(full):
                continue
            try:
                size = os.path.getsize(full)
                mtime = int(os.path.getmtime(full))
            except Exception:
                size = 0
                mtime = 0
            files.append({"filename": fn, "size": size, "mtime": mtime})
        files.sort(key=lambda x: x["filename"])
        manifest_path = os.path.join(fp, "manifest.json")
        manifest = []
        if os.path.isfile(manifest_path):
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)
            except Exception:
                manifest = []
        latent_count = sum(
            1 for fn in os.listdir(fp) if fn.lower().endswith(".latent")
        )
        dirs.append({
            "folder": name,
            "file_count": len(files),
            "total_size": sum(f["size"] for f in files),
            "files": files,
            "manifest": manifest,
            "latent_count": latent_count,
        })
    dirs.sort(key=lambda x: x["folder"], reverse=True)
    return dirs


if _SERVER_OK:
    _routes = PromptServer.instance.routes

    @_routes.get("/qibo/lyric_seg/list")
    async def qibo_lyric_seg_list(request):
        dirs = _list_lyric_dirs()
        return web.json_response({"dirs": dirs, "root": _output_dir()})

    @_routes.post("/qibo/lyric_seg/delete")
    async def qibo_lyric_seg_delete(request):
        try:
            data = await request.json()
        except Exception:
            data = {}
        items = data.get("items", []) or []
        remove_latents = bool(data.get("remove_latents", False))
        removed = 0
        errors = []
        for it in items:
            folder = it.get("folder", "")
            filename = it.get("filename", "")
            if not _is_safe_name(folder) or not _is_safe_name(filename):
                errors.append(f"{folder}/{filename}: 非法名称")
                continue
            fp = os.path.join(_output_dir(), folder, filename)
            if os.path.isfile(fp):
                try:
                    os.remove(fp)
                    removed += 1
                except Exception as e:
                    errors.append(f"{folder}/{filename}: {e}")
            if remove_latents:
                base = filename.rsplit(".", 1)[0]
                latent_name = base + ".latent"
                latent_path = os.path.join(_output_dir(), folder, latent_name)
                if os.path.isfile(latent_path):
                    try:
                        os.remove(latent_path)
                    except Exception:
                        pass
        return web.json_response({"ok": True, "removed": removed, "errors": errors})

    @_routes.post("/qibo/lyric_seg/concat")
    async def qibo_lyric_seg_concat(request):
        try:
            data = await request.json()
        except Exception:
            data = {}
        items = data.get("items", []) or []
        if not items:
            return web.json_response({"ok": False, "error": "未选择任何视频"})
        ffmpeg = _ffmpeg_path()
        if not ffmpeg:
            return web.json_response({"ok": False, "error": "未找到 ffmpeg，请安装 ffmpeg 或 imageio-ffmpeg"})
        paths = []
        for it in items:
            folder = it.get("folder", "")
            filename = it.get("filename", "")
            if not _is_safe_name(folder) or not _is_safe_name(filename):
                continue
            fp = os.path.join(_output_dir(), folder, filename)
            if os.path.isfile(fp):
                paths.append(fp)
        if not paths:
            return web.json_response({"ok": False, "error": "选中文件均不存在"})
        out_dir = _output_dir()
        os.makedirs(out_dir, exist_ok=True)
        out_name = f"qibo_lyric_concat_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.mp4"
        out_path = os.path.join(out_dir, out_name)
        list_path = out_path + ".txt"
        with open(list_path, "w", encoding="utf-8") as f:
            for p in paths:
                esc = p.replace("'", "\\'")
                f.write(f"file '{esc}'\n")
        try:
            cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                   "-i", list_path, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                   "-pix_fmt", "yuv420p", out_path]
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1800)
            if proc.returncode != 0:
                err = proc.stderr.decode("utf-8", errors="replace")
                return web.json_response({"ok": False, "error": f"ffmpeg 合成失败: {err}"})
        finally:
            try:
                os.remove(list_path)
            except Exception:
                pass
        size = os.path.getsize(out_path) if os.path.isfile(out_path) else 0
        return web.json_response({
            "ok": True,
            "filename": out_name,
            "subfolder": "",
            "type": "output",
            "size": size,
            "url": f"/view?filename={out_name}&type=output&subfolder=",
        })


class QIBOLyricSegmentManagerNode:
    """列举歌词分段视频目录，前端支持勾选删除/合成/下载。"""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {}}

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("info",)
    FUNCTION = "run"
    OUTPUT_NODE = True
    CATEGORY = "QIBO/H3"

    def run(self):
        dirs = _list_lyric_dirs()
        total = sum(d["file_count"] for d in dirs)
        return (f"共 {len(dirs)} 个分段目录，{total} 个分段视频。请在节点界面操作。",)


NODE_CLASS_MAPPINGS = {
    "QIBOLyricSegmentManagerNode": QIBOLyricSegmentManagerNode,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "QIBOLyricSegmentManagerNode": "qibo 歌词分段视频管理",
}