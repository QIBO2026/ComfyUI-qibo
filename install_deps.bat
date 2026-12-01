@echo off
chcp 65001 >nul
echo ============================================
echo   ComfyUI-QIBO 依赖自动安装
echo ============================================
echo.

echo [1/3] 安装 requirements.txt 中的依赖...
python -m pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo ⚠ 部分依赖安装有警告，继续尝试安装平台专属包
)

echo.
echo [2/3] 安装 triton (Windows 版)...
python -m pip install triton-windows
if %errorlevel% neq 0 (
    echo ⚠ triton-windows 安装失败，可能不支持当前环境，跳过
)

echo.
echo [3/3] 验证关键依赖是否已安装...
python -c "import cv2; print('  opencv-python:', cv2.__version__)" 2>nul || echo "  ❌ opencv-python 未安装"
python -c "import imageio_ffmpeg; print('  imageio-ffmpeg: OK')" 2>nul || echo "  ❌ imageio-ffmpeg 未安装"
python -c "import triton; print('  triton: OK')" 2>nul || echo "  ❌ triton 未安装"
python -c "import matrix_nio; print('  matrix-nio: OK')" 2>nul || echo "  ❌ matrix-nio 未安装"
python -c "import OpenGL_accelerate; print('  PyOpenGL_accelerate: OK')" 2>nul || echo "  ❌ PyOpenGL_accelerate 未安装"

echo.
echo ============================================
echo ✅ 依赖安装完成！请重启 ComfyUI 使更新生效
echo ============================================
pause