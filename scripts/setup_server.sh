#!/usr/bin/env bash
# 在 Linux 服务器上准备转写环境。
# 用法：bash scripts/setup_server.sh [venv路径]
#
# 说明：
# - 默认使用清华 PyPI 镜像，国内环境下载更快。
# - FunASR 模型从 ModelScope 拉取（HuggingFace 在部分网络下不可达）。
# - 不安装系统级 ffmpeg：PyAV 自带解码能力，避免需要 sudo。

set -euo pipefail

VENV="${1:-$HOME/asr_env}"
PIP_MIRROR="${PIP_MIRROR:-https://pypi.tuna.tsinghua.edu.cn/simple}"

echo "==> 创建虚拟环境: $VENV"
python3 -m venv "$VENV"

echo "==> 升级 pip"
"$VENV/bin/pip" install -q -i "$PIP_MIRROR" --upgrade pip

echo "==> 安装基础依赖"
"$VENV/bin/pip" install -i "$PIP_MIRROR" requests numpy pyyaml av

echo "==> 安装 FunASR 与 PyTorch（体积较大，请耐心等待）"
"$VENV/bin/pip" install -i "$PIP_MIRROR" funasr modelscope torch torchaudio

echo "==> 验证"
"$VENV/bin/python" - <<'PY'
import sys
print("python", sys.version.split()[0])
import av, numpy
print("av", av.__version__, "| numpy", numpy.__version__)
try:
    import torch
    print("torch", torch.__version__, "| cuda:", torch.cuda.is_available())
    if torch.cuda.is_available():
        print("device:", torch.cuda.get_device_name(0))
except ImportError:
    print("torch 未安装（仅音频抽取模式可用）")
try:
    import funasr
    print("funasr", funasr.__version__)
except ImportError:
    print("funasr 未安装（无法转写）")
PY

echo
echo "==> 完成。使用方式："
echo "    $VENV/bin/python -m src.cli --help"
echo "    或先激活：source $VENV/bin/activate"
