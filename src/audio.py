"""音频抽取与分析。

设计要点（均为实测结论，改动前请先读 docs/architecture.md）：

1. 必须携带 User-Agent，否则 CDN 返回内容会导致 PyAV 抛 InvalidDataError。
2. 全程流式解码：视频数据只在内存流过，落盘只有音频。
3. 录播设备增益普遍偏低，直接送 VAD 会被判为静音，需要先归一化。
4. 归一化要设上限，否则会把底噪放大成"伪语音"，诱导 ASR 产生幻觉。
"""

from __future__ import annotations

import wave
from pathlib import Path
from typing import Any

import av
import numpy as np

from .config import Config


class AudioError(RuntimeError):
    pass


def _open(url: str, cfg: Config) -> av.container.InputContainer:
    try:
        return av.open(
            url,
            options={"user_agent": cfg.user_agent, "referer": cfg.referer},
            timeout=(cfg.timeout_open, cfg.timeout_read),
        )
    except av.AVError as e:
        raise AudioError(
            f"打开媒体失败: {e}\n"
            "常见原因：缺少 User-Agent 头、链接已失效、或该视频没有音频轨。"
        ) from e


def probe_container(url: str, cfg: Config) -> dict[str, Any]:
    """读取容器基本信息，不落盘。"""
    c = _open(url, cfg)
    try:
        audio = [s for s in c.streams if s.type == "audio"]
        info: dict[str, Any] = {
            "duration_sec": (c.duration / 1_000_000) if c.duration else None,
            "format": c.format.name,
            "has_audio": bool(audio),
            "audio_codec": audio[0].codec_context.name if audio else None,
            "audio_rate": audio[0].rate if audio else None,
            "audio_layout": audio[0].layout.name if audio else None,
        }
        return info
    finally:
        c.close()


def extract_audio(
    url: str,
    out_wav: str | Path,
    cfg: Config,
    start_sec: float | None = None,
    duration_sec: float | None = None,
) -> dict[str, Any]:
    """把音轨抽成 16k 单声道 16bit WAV，视频不落盘。

    start_sec / duration_sec 用于只抽片段做试听或质量抽检。
    """
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)

    c = _open(url, cfg)
    try:
        audio_streams = [s for s in c.streams if s.type == "audio"]
        if not audio_streams:
            raise AudioError("该媒体没有音频流")
        stream = audio_streams[0]

        if start_sec:
            c.seek(int(start_sec * 1_000_000), any_frame=False, backward=True)

        resampler = av.AudioResampler(
            format="s16", layout="mono", rate=cfg.sample_rate
        )
        w = wave.open(str(out_wav), "wb")
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(cfg.sample_rate)

        written = 0
        limit = int(cfg.sample_rate * duration_sec) if duration_sec else None
        try:
            for frame in c.decode(stream):
                if start_sec and frame.time is not None and frame.time < start_sec - 1:
                    continue
                for out_frame in resampler.resample(frame):
                    w.writeframes(out_frame.to_ndarray().tobytes())
                    written += out_frame.samples
                if limit and written >= limit:
                    break
        finally:
            w.close()
        return {
            "path": str(out_wav),
            "seconds": written / cfg.sample_rate,
            "bytes": out_wav.stat().st_size if out_wav.exists() else 0,
        }
    finally:
        c.close()


def analyze_wav(path: str | Path) -> dict[str, Any]:
    """计算峰值与 RMS，用于判断是否有真实语音。"""
    with wave.open(str(path), "rb") as w:
        n = w.getnframes()
        rate = w.getframerate()
        raw = w.readframes(n)
    arr = np.frombuffer(raw, dtype=np.int16)
    if arr.size == 0:
        return {"seconds": 0, "peak": 0, "rms": 0.0}
    peak = int(np.abs(arr).max())
    rms = float(np.sqrt((arr.astype(np.float64) ** 2).mean()))
    return {"seconds": n / rate if rate else 0, "peak": peak, "rms": rms}


def normalize_wav(src: str | Path, dst: str | Path, cfg: Config) -> dict[str, Any]:
    """增益归一化。

    max_gain 是关键：不加限制地放大低增益录音会把底噪抬成伪语音，
    使 VAD 误判、ASR 输出重复幻觉文本。
    """
    with wave.open(str(src), "rb") as w:
        n, rate = w.getnframes(), w.getframerate()
        ch, width = w.getnchannels(), w.getsampwidth()
        raw = w.readframes(n)

    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    peak = float(np.abs(arr).max()) if arr.size else 0.0
    target = cfg.target_peak_ratio * 32767.0
    gain = min(cfg.max_gain, target / peak) if peak > 0 else 1.0

    out = np.clip(arr * gain, -32768, 32767).astype(np.int16)
    with wave.open(str(dst), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(out.tobytes())

    return {
        "peak_before": peak,
        "gain": gain,
        "peak_after": int(np.abs(out).max()) if out.size else 0,
        "path": str(dst),
    }


def sample_speech_profile(
    url: str, cfg: Config, points: tuple[int, ...] = (300, 900, 1800, 2700)
) -> list[dict[str, Any]]:
    """在若干时间点采样，判断该视频是否真的录到了声音。

    用于在批量处理前做一次体检，避免对无声录播做无用转写。
    """
    results: list[dict[str, Any]] = []
    for t in points:
        tmp = Path(cfg.work_dir) / f"_probe_{t}.wav"
        try:
            extract_audio(url, tmp, cfg, start_sec=t, duration_sec=15)
            stat = analyze_wav(tmp)
            results.append(
                {
                    "at_sec": t,
                    "peak": stat["peak"],
                    "rms": round(stat["rms"], 1),
                    "has_speech": stat["peak"] > cfg.silence_peak_threshold,
                }
            )
        except AudioError as e:
            results.append({"at_sec": t, "error": str(e)})
        finally:
            tmp.unlink(missing_ok=True)
    return results
