"""云端 ASR 后端（OpenAI 兼容接口）。

适用于没有 GPU 的机器。兼容任何实现了 /v1/audio/transcriptions 的服务，
例如 OpenAI、SiliconFlow、Groq 等。

两个必须处理的现实约束：

1. 文件大小限制（通常 25 MB）。2 小时 16k 单声道音频约 230 MB，
   必须切片上传，否则直接 413。
2. 时间戳。只有部分模型支持 response_format=verbose_json 并返回 segments。
   不支持时退化为"按切片起点估算"，精度为切片粒度（默认 10 分钟），
   仍可用于定位，但达不到句级。
"""

from __future__ import annotations

import json
import time
import wave
from pathlib import Path

from ..config import Config
from .base import ASRError, TranscriptResult


def _slice_wav(src: Path, out_dir: Path, chunk_sec: int) -> list[tuple[Path, float]]:
    """把 WAV 按固定时长切片，返回 [(路径, 起始秒)]。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    pieces: list[tuple[Path, float]] = []

    with wave.open(str(src), "rb") as w:
        rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        total = w.getnframes()
        step = int(rate * chunk_sec)
        idx = 0
        pos = 0
        while pos < total:
            w.setpos(pos)
            frames = min(step, total - pos)
            data = w.readframes(frames)
            if not data:
                break
            p = out_dir / f"part_{idx:03d}.wav"
            with wave.open(str(p), "wb") as o:
                o.setnchannels(ch)
                o.setsampwidth(width)
                o.setframerate(rate)
                o.writeframes(data)
            pieces.append((p, pos / rate))
            pos += frames
            idx += 1
    return pieces


class OpenAICompatibleASR:
    name = "cloud-openai-compatible"

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        if not cfg.api_key:
            raise ASRError(
                "云端后端需要 API key。请在 config.yaml 填 api_key，"
                "或设置环境变量 TCS_API_KEY。"
            )

    def _post(self, path: Path) -> dict:
        import requests

        url = self.cfg.api_base.rstrip("/") + "/audio/transcriptions"
        headers = {"Authorization": "Bearer " + self.cfg.api_key}
        with open(path, "rb") as f:
            files = {"file": (path.name, f, "audio/wav")}
            data = {"model": self.cfg.api_model, "language": "zh"}
            # 先尝试带时间戳的格式
            for fmt in ("verbose_json", "json"):
                data["response_format"] = fmt
                r = requests.post(
                    url,
                    headers=headers,
                    files=files,
                    data=data,
                    timeout=(self.cfg.timeout_open, 300),
                )
                if r.status_code == 200:
                    try:
                        return r.json()
                    except ValueError:
                        return {"text": r.text}
                if r.status_code in (400, 415) and fmt == "verbose_json":
                    f.seek(0)
                    continue
                raise ASRError(
                    f"云端转写失败 HTTP {r.status_code}: {r.text[:300]}"
                )
        raise ASRError("云端转写失败：无有效响应")

    def transcribe(self, wav_path: str | Path, audio_sec: float = 0.0) -> TranscriptResult:
        wav_path = Path(wav_path)
        if not wav_path.exists():
            raise ASRError(f"音频不存在: {wav_path}")

        tmp_dir = wav_path.parent / (wav_path.stem + "_parts")
        pieces = _slice_wav(wav_path, tmp_dir, self.cfg.cloud_chunk_sec)

        t0 = time.time()
        texts: list[str] = []
        sentences: list[dict] = []
        try:
            for piece, offset in pieces:
                payload = self._post(piece)
                seg_text = (payload.get("text") or "").strip()
                if not seg_text:
                    continue
                texts.append(seg_text)

                segs = payload.get("segments")
                if isinstance(segs, list) and segs:
                    for s in segs:
                        sentences.append(
                            {
                                "start": int((offset + float(s.get("start", 0))) * 1000),
                                "end": int((offset + float(s.get("end", 0))) * 1000),
                                "text": (s.get("text") or "").strip(),
                            }
                        )
                else:
                    # 无句级时间戳，退化为切片粒度
                    sentences.append(
                        {
                            "start": int(offset * 1000),
                            "end": int((offset + self.cfg.cloud_chunk_sec) * 1000),
                            "text": seg_text,
                        }
                    )
        finally:
            for p, _ in pieces:
                p.unlink(missing_ok=True)
            try:
                tmp_dir.rmdir()
            except OSError:
                pass

        elapsed = time.time() - t0
        full = "".join(texts).strip()
        if not full:
            raise ASRError("云端返回内容为空，请检查音频是否有人声")

        return TranscriptResult(
            text=full,
            sentences=sentences,
            elapsed_sec=round(elapsed, 2),
            audio_sec=audio_sec,
            backend=self.name,
        )
