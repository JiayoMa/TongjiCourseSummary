"""本地 FunASR 后端。

适用于有 NVIDIA GPU 的机器，速度最快（实测约 180 倍实时）。
模型从 ModelScope 拉取，国内可达性远好于 HuggingFace。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ..config import Config
from .base import ASRError, TranscriptResult


class LocalFunASR:
    name = "local-funasr"

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._model = None

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        try:
            from funasr import AutoModel
        except ImportError as e:
            raise ASRError(
                "未安装 funasr。可改用云端后端，或执行：\n"
                "  pip install funasr modelscope torch torchaudio\n"
                "参考 scripts/setup_server.sh"
            ) from e

        try:
            self._model = AutoModel(
                model=self.cfg.asr_model,
                vad_model=self.cfg.vad_model,
                punc_model=self.cfg.punc_model,
                device=self.cfg.device,
                disable_update=True,
            )
        except Exception as e:
            raise ASRError(f"加载 FunASR 模型失败: {e}") from e
        return self._model

    def transcribe(self, wav_path: str | Path, audio_sec: float = 0.0) -> TranscriptResult:
        model = self._ensure_model()
        wav_path = Path(wav_path)
        if not wav_path.exists():
            raise ASRError(f"音频不存在: {wav_path}")

        kwargs: dict[str, Any] = {
            "input": str(wav_path),
            "batch_size_s": self.cfg.batch_size_s,
            "sentence_timestamp": True,
        }
        if self.cfg.hotwords:
            kwargs["hotword"] = self.cfg.hotwords

        t0 = time.time()
        try:
            result = model.generate(**kwargs)
        except Exception as e:
            raise ASRError(f"FunASR 转写失败: {e}") from e
        elapsed = time.time() - t0

        item = result[0] if result else {}
        text = (item.get("text") or "").strip()
        if not text:
            raise ASRError(
                "转写结果为空：VAD 判定该音频无人声。\n"
                "先用 probe 子命令确认录播是否真的录到了声音。"
            )

        return TranscriptResult(
            text=text,
            sentences=item.get("sentence_info") or [],
            elapsed_sec=round(elapsed, 2),
            audio_sec=audio_sec,
            backend=self.name,
        )
