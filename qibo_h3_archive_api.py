# -*- coding: utf-8 -*-
"""QIBO H3 接力存档管理 API

配合 js/qibo_h3_archive_manager.js 的存档管理弹窗，支持切换/浏览任意目录：
  GET  /qibo/h3_archives?dir=…          列出目录下的 .pt 存档（文件名/大小/时间）
  GET  /qibo/h3_archives/browse?path=…  浏览目录（子目录 + 上级 + 快捷位置 + .pt 数量）
  POST /qibo/h3_archives/delete         删除选中存档（names: 文件名数组，dir: 目录）

dir 留空 = output/qibo_h3；相对路径按 output 目录解析；支持绝对路径与 ~。
"""

import os
import time

try:
    from server import PromptServer
    from aiohttp import web
    SERVER_AVAILABLE = True
except ImportError:
    SERVER_AVAILABLE = False

import folder_paths

from .qibo_h3_selflift_relay_node import _RELAY_DIR_NAME


def _output_dir():
    return folder_paths.get_output_directory()


def _default_dir():
    return os.path.join(_output_dir(), _RELAY_DIR_NAME)


def _resolve_dir(raw):
    raw = (raw or "").strip().strip('"').strip("'")
    if not raw:
        return os.path.normpath(_default_dir())
    raw = os.path.expanduser(raw)
    if not os.path.isabs(raw):
        raw = os.path.join(_output_dir(), raw)
    return os.path.normpath(raw)


def _shortcuts():
    items = [
        ("存档目录 output/qibo_h3", _default_dir()),
        ("output", _output_dir()),
        ("input", folder_paths.get_input_directory()),
        ("ComfyUI 根目录", folder_paths.base_path),
        ("用户主目录", os.path.expanduser("~")),
    ]
    out, seen = [], set()
    for name, p in items:
        try:
            p = os.path.normpath(os.path.abspath(p))
        except OSError:
            continue
        if p in seen:
            continue
        seen.add(p)
        out.append({"name": name, "path": p})
    return out


def _list_archives(d):
    items = []
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".pt"):
            continue
        fp = os.path.join(d, fn)
        try:
            items.append({
                "name": fn,
                "path": fp,
                "size_mb": round(os.path.getsize(fp) / 1048576, 2),
                "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(fp))),
            })
        except OSError:
            continue
    return items


def register_server_routes():
    if not SERVER_AVAILABLE:
        return

    routes = PromptServer.instance.routes

    @routes.get("/qibo/h3_archives")
    async def qibo_h3_archives_list(request):
        d = _resolve_dir(request.rel_url.query.get("dir", ""))
        try:
            items = _list_archives(d)
        except OSError as e:
            return web.json_response({
                "archives": [], "dir": d, "default_dir": _default_dir(), "error": str(e),
            })
        return web.json_response({"archives": items, "dir": d, "default_dir": _default_dir()})

    @routes.get("/qibo/h3_archives/browse")
    async def qibo_h3_archives_browse(request):
        d = _resolve_dir(request.rel_url.query.get("path", ""))
        base = {"dir": d, "default_dir": _default_dir(), "shortcuts": _shortcuts()}
        if not os.path.isdir(d):
            base.update({"error": "目录不存在: " + d, "dirs": [], "parent": "", "pt_count": 0})
            return web.json_response(base, status=400)
        dirs, pt_count = [], 0
        try:
            for name in sorted(os.listdir(d)):
                if name.startswith("."):
                    continue
                fp = os.path.join(d, name)
                if os.path.isdir(fp):
                    dirs.append({"name": name, "path": fp})
                elif name.endswith(".pt"):
                    pt_count += 1
        except OSError as e:
            base.update({"error": str(e), "dirs": [], "parent": "", "pt_count": 0})
            return web.json_response(base, status=400)
        parent = os.path.dirname(d)
        if parent == d:
            parent = ""
        base.update({"dirs": dirs, "parent": parent, "pt_count": pt_count})
        return web.json_response(base)

    @routes.post("/qibo/h3_archives/delete")
    async def qibo_h3_archives_delete(request):
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"error": "invalid json"}, status=400)
        names = data.get("names") or []
        d = _resolve_dir(data.get("dir", ""))
        deleted, errors = [], []
        for name in names:
            if (not isinstance(name, str) or not name.endswith(".pt")
                    or os.path.basename(name) != name):
                errors.append(str(name))
                continue
            fp = os.path.join(d, name)
            try:
                os.remove(fp)
                deleted.append(name)
            except OSError as e:
                errors.append("{}: {}".format(name, e))
        return web.json_response({"deleted": deleted, "errors": errors, "dir": d})
