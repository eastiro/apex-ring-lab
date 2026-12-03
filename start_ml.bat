@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title ALGS Ring Lab - ML 探圈引擎

where python >nul 2>nul
if errorlevel 1 (
  echo [x] 没找到 python。请先安装 Python 3.10+ 并勾选 Add to PATH。
  pause
  exit /b 1
)

echo [1/3] 检查依赖 ...
python -c "import numpy, lightgbm" >nul 2>nul
if errorlevel 1 (
  echo     缺少 numpy / lightgbm，正在安装 ...
  python -m pip install --quiet numpy lightgbm
  if errorlevel 1 (
    echo [x] 安装失败。请手动执行: python -m pip install numpy lightgbm
    pause
    exit /b 1
  )
)

echo [2/3] 检查模型产物 ...
if not exist "data\ml\meta.json" (
  echo     未找到 data\ml\meta.json，正在训练 + 导出（首次约 15-20 分钟）...
  python scripts\train_predictor.py
  if errorlevel 1 ( echo [x] 训练失败 & pause & exit /b 1 )
  python scripts\export_model.py
  if errorlevel 1 ( echo [x] 导出失败 & pause & exit /b 1 )
)

echo [3/3] 启动本地 ML 推理服务 ...
set PORT=8899
python server.py --port %PORT%
pause