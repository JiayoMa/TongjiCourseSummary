"""语音转写（FunASR Paraformer）。

选型理由：中文场景下 Paraformer 优于 whisper 系列，且原生输出标点与句级时间戳；
模型从 ModelScope 拉取，国内可达性远好于 HuggingFace。

关于热词：专业课程（如机器学习、医学、法学）术语识别错误率高，
应通过 hotwords 注入领域词表，这是提升转写可用性最有效的一步。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .config import Config


class ASRError(RuntimeError):
    pass


def _fmt_ts(ms: float) -> str:
    s = int(ms // 1000)
    return "%02d:%02d:%02d" % (s // 3600, (s % 3600) // 60, s % 60)


class Transcriber:
    """封装 FunASR，模型只加载一次。"""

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
                "未安装 funasr。请先执行：\n"
                "  pip install funasr modelscope torch torchaudio\n"
                "详见 scripts/setup_server.sh"
            ) from e

        kwargs: dict[str, Any] = {
            "model": self.cfg.asr_model,
            "vad_model": self.cfg.vad_model,
            "punc_model": self.cfg.punc_model,
            "device": self.cfg.device,
            "disable_update": True,
        }
        try:
            self._model = AutoModel(**kwargs)
        except Exception as e:  # 模型下载失败、显存不足等
            raise ASRError(f"加载 ASR 模型失败: {e}") from e
        return self._model

    def transcribe(self, wav_path: str | Path) -> dict[str, Any]:
        """转写单个 WAV，返回文本、句级时间戳与性能指标。"""
        model = self._ensure_model()
        wav_path = Path(wav_path)
        if not wav_path.exists():
            raise ASRError(f"音频不存在: {wav_path}")

        gen_kwargs: dict[str, Any] = {
            "input": str(wav_path),
            "batch_size_s": self.cfg.batch_size_s,
            "sentence_timestamp": True,
        }
        if self.cfg.hotwords:
            gen_kwargs["hotword"] = self.cfg.hotwords

        t0 = time.time()
        try:
            result = model.generate(**gen_kwargs)
        except Exception as e:
            raise ASRError(f"转写失败: {e}") from e
        elapsed = time.time() - t0

        item = result[0] if result else {}
        text = item.get("text", "") or ""
        sentences = item.get("sentence_info", []) or []

        # 空结果通常意味着 VAD 判定整段无语音
        if not text.strip():
            raise ASRError(
                "转写结果为空：VAD 判定该音频无人声。\n"
                "请先用 audio.sample_speech_profile 检查原始音量；"
                "若录播本身没有声音，任何 ASR 都无法恢复。"
            )

        return {
            "text": text,
            "sentences": sentences,
            "chars": len(text),
            "sentence_count": len(sentences),
            "elapsed_sec": round(elapsed, 2),
            "speedup": round((item.get("duration", 0) or 0) / elapsed, 1) if elapsed > 0 else None,
        }


def format_timed(sentences: list[dict[str, Any]]) -> str:
    """把句级时间戳渲染成 [HH:MM:SS] 文本，便于回查原片。"""
    lines = []
    for s in sentences:
        start = s.get("start", 0)
        txt = (s.get("text") or "").strip()
        if txt:
            lines.append("[%s] %s" % (_fmt_ts(start), txt))
    return "\n".join(lines)


def timeline_outline(
    sentences: list[dict[str, Any]], window_sec: int = 300, per_window: int = 2
) -> str:
    """按时间窗聚合，生成课程时间线骨架。

    用于快速把握长课结构，避免一次性通读全文。
    """
    buckets: dict[int, list[str]] = {}
    for s in sentences:
        sec = int(s.get("start", 0) // 1000)
        txt = (s.get("text") or "").strip()
        if txt:
            buckets.setdefault(sec // window_sec, []).append(txt)

    out = []
    for k in sorted(buckets):
        texts = buckets[k]
        # 取长度适中的句子作为该时段代表，避免过长或碎片
        picks = sorted(texts, key=lambda x: abs(len(x) - 60))[:per_window]
        mm = (k * window_sec) // 60
        out.append("[%02d:%02d] %s" % (mm // 60, mm % 60, " ".join(picks)[:150]))
    return "\n".join(out)
