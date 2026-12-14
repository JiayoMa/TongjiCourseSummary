"""ASR 后端包。

两种后端，按 config.asr_backend 切换：

- local  : 本地 FunASR，需要 GPU，约 180 倍实时（推荐有显卡时使用）
- cloud  : OpenAI 兼容接口，无 GPU 也能用，按量计费

统一入口：

    from src.asr import create_backend
    backend = create_backend(cfg)
    result = backend.transcribe("audio.wav", audio_sec=600)
"""

from __future__ import annotations

from ..config import Config
from .base import ASRError, ASRBackend, TranscriptResult, format_timed, fmt_ts, timeline_outline
from .cloud import OpenAICompatibleASR
from .local import LocalFunASR

__all__ = [
    "ASRError",
    "ASRBackend",
    "TranscriptResult",
    "format_timed",
    "fmt_ts",
    "timeline_outline",
    "LocalFunASR",
    "OpenAICompatibleASR",
    "create_backend",
]


def create_backend(cfg: Config) -> ASRBackend:
    """按配置创建后端。"""
    kind = (cfg.asr_backend or "local").lower()
    if kind in ("local", "funasr"):
        return LocalFunASR(cfg)
    if kind in ("cloud", "openai", "api"):
        return OpenAICompatibleASR(cfg)
    raise ASRError(
        f"未知的 asr_backend: {kind}。可选：local / cloud"
    )
