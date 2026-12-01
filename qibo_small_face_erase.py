"""QIBO 小脸涂抹节点 · 纯算法实现

用途：参考图里同时站着多个人像视角（一张主视图大脸 + 若干张正面/侧面小脸），
送进大模型当参考时，小脸会把模型的注意力分走，主脸还原度下降。
这里把所有"非主视图"的人脸整片涂成纯色，身体和头发照旧不动。

做法：
1. face_yolov8m 检出全部人脸，阈值放宽到 0.12（实测纯侧脸 conf 0.81，能检出）
2. 按框面积降序排，前 keep_top 张算主脸保留，其余全算小脸
3. 小脸框居中放大 scale 倍（YOLO 对纯侧脸框得偏窄，不放大鼻子和嘴会露在框外）
4. 圆角矩形 + 高斯羽化，避免硬直角切边
5. 填充色默认取画布四边中位色，纯白/纯色背景素材都能贴合；也可指定纯白/纯黑/中灰
"""

import os


import numpy as np
import torch

__all__ = ["erase_small_faces", "FILL_CHOICES", "QIBOSmallFaceEraseNode"]

FILL_CHOICES = ["自动背景", "纯白", "纯黑", "中灰"]

_PRESET = {
    "纯白": (255, 255, 255),
    "纯黑": (0, 0, 0),
    "中灰": (128, 128, 128),
}

_YOLO_CACHE = {}


def _ensure_cv2():
    try:
        import cv2
        return cv2
    except ImportError:
        import subprocess
        import sys

        print("[小脸涂抹] opencv-python 未安装，自动安装中（华为镜像源）...")
        subprocess.check_call([
            sys.executable, "-m", "pip", "install", "opencv-python",
            "-i", "https://mirrors.huaweicloud.com/repository/pypi/simple",
            "--trusted-host", "mirrors.huaweicloud.com",
        ])
        print("[小脸涂抹] opencv-python 安装完成")
        import cv2
        return cv2


def _ensure_ultralytics():
    try:
        import ultralytics
    except ImportError:
        import subprocess
        import sys

        print("[小脸涂抹] ultralytics 未安装，自动安装中（华为镜像源）...")
        subprocess.check_call([
            sys.executable, "-m", "pip", "install", "ultralytics",
            "-i", "https://mirrors.huaweicloud.com/repository/pypi/simple",
            "--trusted-host", "mirrors.huaweicloud.com",
        ])
        print("[小脸涂抹] ultralytics 安装完成")


def _load_yolo(model_path):
    key = os.path.abspath(model_path)
    if key not in _YOLO_CACHE:
        _ensure_ultralytics()
        from ultralytics import YOLO

        _YOLO_CACHE.clear()
        _YOLO_CACHE[key] = YOLO(model_path)
    return _YOLO_CACHE[key]


def _face_boxes(bgr, model_path, conf=0.12):
    model = _load_yolo(model_path)
    res = model.predict(bgr, conf=conf, verbose=False)
    if not res:
        return []
    boxes = res[0].boxes
    if boxes is None or len(boxes) == 0:
        return []
    return [tuple(map(float, b)) for b in boxes.xyxy.cpu().numpy()]


def _bg_color(rgb):
    b = max(2, min(rgb.shape[0], rgb.shape[1]) // 100)
    edge = np.concatenate([
        rgb[:b].reshape(-1, 3), rgb[-b:].reshape(-1, 3),
        rgb[:, :b].reshape(-1, 3), rgb[:, -b:].reshape(-1, 3),
    ])
    return tuple(int(round(v)) for v in np.median(edge, axis=0))


def _round_rect(mask, xa, ya, xb, yb, ratio):
    cv2 = _ensure_cv2()
    ww, hh = xb - xa, yb - ya
    r = int(min(ww, hh) * max(0.0, min(ratio, 0.5)))
    if r < 2:
        mask[ya:yb, xa:xb] = 1.0
        return
    r = min(r, ww // 2, hh // 2)
    cv2.rectangle(mask, (xa + r, ya), (xb - r, yb), 1.0, -1)
    cv2.rectangle(mask, (xa, ya + r), (xb, yb - r), 1.0, -1)
    for cx in (xa + r, xb - r):
        for cy in (ya + r, yb - r):
            cv2.circle(mask, (cx, cy), r, 1.0, -1)


def erase_small_faces(rgb, yolo_path, conf=0.12, keep_top=1, scale=1.8,
                      round_ratio=0.25, feather=2.0, fill="自动背景"):
    h, w = rgb.shape[:2]
    empty = np.zeros((h, w), np.float32)

    try:
        boxes = _face_boxes(np.ascontiguousarray(rgb[:, :, ::-1]), yolo_path, conf)
    except Exception as e:
        print(f"[小脸涂抹] 人脸检测失败（{e}），原图返回")
        return rgb, empty, 0, 0

    n = len(boxes)
    keep_top = max(0, int(keep_top))
    if n <= keep_top:
        print(f"[小脸涂抹] 检出 {n} 张脸、保留 {keep_top} 张，没有要涂的")
        return rgb, empty, n, 0

    boxes.sort(key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True)
    targets = boxes[keep_top:]

    color = _PRESET.get(fill) or _bg_color(rgb)

    mask = np.zeros((h, w), np.float32)
    for x0, y0, x1, y1 in targets:
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        hw, hh = (x1 - x0) * scale / 2.0, (y1 - y0) * scale / 2.0
        xa = max(0, int(round(cx - hw)))
        ya = max(0, int(round(cy - hh)))
        xb = min(w, int(round(cx + hw)))
        yb = min(h, int(round(cy + hh)))
        if xb <= xa or yb <= ya:
            continue
        _round_rect(mask, xa, ya, xb, yb, round_ratio)

    if feather and feather > 0:
        cv2 = _ensure_cv2()
        mask = cv2.GaussianBlur(mask, (0, 0), float(feather))
    mask = np.clip(mask, 0.0, 1.0)

    a = mask[..., None]
    out = rgb.astype(np.float32) * (1.0 - a) + np.array(color, np.float32) * a
    out = np.clip(out + 0.5, 0, 255).astype(np.uint8)

    print(f"[小脸涂抹] 检出 {n} 张脸，涂掉 {len(targets)} 张（保留最大 {keep_top} 张），填充色 {color}")
    return out, mask, n, len(targets)


_MODELSCOPE_URL = "https://www.modelscope.cn/datasets/lanren/fahuo/resolve/master/face_yolov8m.pt"


def _download_model(dest_path):
    import urllib.request

    print(f"[小脸涂抹] 模型不存在，开始下载 face_yolov8m.pt ...")
    try:
        urllib.request.urlretrieve(_MODELSCOPE_URL, dest_path)
        print(f"[小脸涂抹] 下载完成：{dest_path}")
    except Exception as e:
        raise RuntimeError(
            f"自动下载人脸检测模型失败（{e}），请手动下载 "
            f"{_MODELSCOPE_URL} 放到 {os.path.dirname(dest_path)} 目录下"
        )


def _face_bbox_models():
    import folder_paths

    d = os.path.join(folder_paths.models_dir, "ultralytics", "bbox")
    os.makedirs(d, exist_ok=True)
    if not os.path.isdir(d):
        return ["face_yolov8m.pt"]
    files = sorted(f for f in os.listdir(d) if f.lower().endswith((".pt", ".onnx")))
    return files or ["face_yolov8m.pt"]


class QIBOSmallFaceEraseNode:
    """把小脸涂成纯色，让大模型只参考主视图那张大脸。

    多视角人像参考图（一张大脸 + 若干张正面/侧面小脸）直接喂给大模型时，
    小脸会把注意力分走。这里按"面积最大的那张算主脸"把其余的整片涂掉。

    全流程纯 CV，不加载任何大模型：YOLO 检脸 + 圆角矩形填色，1 秒内出结果。
    身体、头发、衣服一律不动，只盖住脸。
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "人脸模型": (_face_bbox_models(), {
                    "tooltip": "人脸检测模型，位于 models/ultralytics/bbox/",
                }),
                "检测阈值": ("FLOAT", {
                    "default": 0.12, "min": 0.02, "max": 0.90, "step": 0.01,
                    "tooltip": "放低才能检出纯侧脸（实测侧脸 conf 0.81）；"
                               "如果画面里的非人脸被误涂，就调高一些",
                }),
                "保留脸数": ("INT", {
                    "default": 1, "min": 0, "max": 8, "step": 1,
                    "tooltip": "按面积从大到小保留前几张脸不涂。"
                               "1 = 只留最大的主脸（常用）；0 = 全涂；2 = 主脸 + 第二大的也留着",
                }),
                "涂抹倍数": ("FLOAT", {
                    "default": 1.8, "min": 1.0, "max": 4.0, "step": 0.1,
                    "tooltip": "小脸框居中放大倍数。YOLO 对纯侧脸框得偏窄，1.5 倍会露鼻子和嘴，"
                               "1.8 倍实测刚好全盖住、头发基本还在；2.2 以上开始吃头发",
                }),
                "填充色": (FILL_CHOICES, {
                    "default": "自动背景",
                    "tooltip": "自动背景 = 取画布四边像素的中位色，纯色背景素材最贴合、看不出补丁",
                }),
            },
        }

    RETURN_TYPES = ("IMAGE", "MASK")
    RETURN_NAMES = ("image", "mask")
    FUNCTION = "run"
    CATEGORY = "QIBO_API"

    def run(self, image, **kw):
        import folder_paths

        def num(v, d):
            try:
                f = float(v)
                return f if f == f else float(d)
            except (TypeError, ValueError):
                return float(d)

        conf = num(kw.get("检测阈值"), 0.12)
        keep = int(num(kw.get("保留脸数"), 1))
        scale = num(kw.get("涂抹倍数"), 1.8)
        fill = kw.get("填充色") or "自动背景"
        if fill not in FILL_CHOICES:
            fill = "自动背景"

        yolo_name = kw.get("人脸模型") or "face_yolov8m.pt"
        yolo_dir = os.path.join(folder_paths.models_dir, "ultralytics", "bbox")
        os.makedirs(yolo_dir, exist_ok=True)
        yolo_path = os.path.join(yolo_dir, yolo_name)
        if not os.path.exists(yolo_path):
            _download_model(yolo_path)

        outs, masks = [], []
        for i in range(image.shape[0]):
            arr = (image[i].detach().cpu().numpy() * 255.0 + 0.5).clip(0, 255).astype(np.uint8)
            o, m, _nf, _ne = erase_small_faces(
                arr, yolo_path, conf=conf, keep_top=keep, scale=scale, fill=fill,
            )
            outs.append(o)
            masks.append(m)

        batch = np.stack([o.astype(np.float32) / 255.0 for o in outs], axis=0)
        mask = np.stack(masks, axis=0).astype(np.float32)

        return (torch.from_numpy(batch), torch.from_numpy(mask))


NODE_CLASS_MAPPINGS = {
    "QIBOSmallFaceEraseNode": QIBOSmallFaceEraseNode,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "QIBOSmallFaceEraseNode": "qibo 小脸涂抹",
}