"""ASR 后端抽象与通用工具。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class ASRError(RuntimeError):
    """转写失败。"""


@dataclass
class TranscriptResult:
    """统一的转写结果。"""

    text: str
    sentences: list[dict[str, Any]] = field(default_factory=list)
    elapsed_sec: float = 0.0
    audio_sec: float = 0.0
    backend: str = ""

    @property
    def chars(self) -> int:
        return len(self.text)

    @property
    def sentence_count(self) -> int:
        return len(self.sentences)

    @property
    def speedup(self) -> float | None:
        if self.elapsed_sec > 0 and self.audio_sec > 0:
            return round(self.audio_sec / self.elapsed_sec, 1)
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "sentences": self.sentences,
            "chars": self.chars,
            "sentence_count": self.sentence_count,
            "elapsed_sec": self.elapsed_sec,
            "speedup": self.speedup,
            "backend": self.backend,
        }


class ASRBackend(Protocol):
    """转写后端接口。新增后端只需实现 transcribe。"""

    name: str

    def transcribe(self, wav_path: str | Path, audio_sec: float = 0.0) -> TranscriptResult:
        ...


def fmt_ts(ms: float) -> str:
    s = int(ms // 1000)
    return "%02d:%02d:%02d" % (s // 3600, (s % 3600) // 60, s % 60)


def format_timed(sentences: list[dict[str, Any]]) -> str:
    """把句级时间戳渲染成 [HH:MM:SS] 文本，便于回查原片。"""
    lines = []
    for s in sentences:
        txt = (s.get("text") or "").strip()
        if txt:
            lines.append("[%s] %s" % (fmt_ts(s.get("start", 0)), txt))
    return "\n".join(lines)


def timeline_outline(
    sentences: list[dict[str, Any]], window_sec: int = 300, per_window: int = 2
) -> str:
    """按时间窗聚合，生成课程时间线骨架，便于快速把握长课结构。"""
    buckets: dict[int, list[str]] = {}
    for s in sentences:
        txt = (s.get("text") or "").strip()
        if txt:
            sec = int(s.get("start", 0) // 1000)
            buckets.setdefault(sec // window_sec, []).append(txt)

    out = []
    for k in sorted(buckets):
        picks = sorted(buckets[k], key=lambda x: abs(len(x) - 60))[:per_window]
        mm = (k * window_sec) // 60
        out.append("[%02d:%02d] %s" % (mm // 60, mm % 60, " ".join(picks)[:150]))
    return "\n".join(out)
