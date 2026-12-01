import sys
import subprocess
import importlib
import platform


REQUIRED_PACKAGES = {
    "cv2": "opencv-python",
    "imageio_ffmpeg": "imageio-ffmpeg",
    "matrix_nio": "matrix-nio",
    "OpenGL_accelerate": "PyOpenGL_accelerate",
}

PLATFORM_PACKAGES = {
    "Windows": {"triton": "triton-windows"},
    "Darwin": {"triton": "triton"},
    "Linux": {"triton": "triton"},
}


def _is_package_available(import_name):
    try:
        importlib.import_module(import_name)
        return True
    except ImportError:
        return False


def _pip_install(package_name):
    try:
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", package_name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception:
        return False


def auto_install_dependencies():
    missing = []
    for import_name, pip_name in REQUIRED_PACKAGES.items():
        if not _is_package_available(import_name):
            missing.append((import_name, pip_name))

    plat = platform.system()
    plat_pkgs = PLATFORM_PACKAGES.get(plat, PLATFORM_PACKAGES["Linux"])
    for import_name, pip_name in plat_pkgs.items():
        if not _is_package_available(import_name):
            missing.append((import_name, pip_name))

    if not missing:
        return

    print(f"[QIBO] 检测到 {len(missing)} 个缺失依赖，开始自动安装...")
    for import_name, pip_name in missing:
        print(f"[QIBO] 正在安装 {pip_name} ...")
        success = _pip_install(pip_name)
        if success:
            print(f"[QIBO] ✅ {pip_name} 安装成功")
        else:
            print(f"[QIBO] ⚠️ {pip_name} 安装失败，请手动执行: pip install {pip_name}")

    print("[QIBO] 依赖自动安装流程结束")