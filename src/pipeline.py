"""处理流水线：抽取 → 归一化 → 转写 → 落盘。

设计原则：
- 视频零落盘，只保留音频与文本。
- 断点续跑：已完成的讲次记录在 manifest.json，重跑自动跳过。
- 单讲失败不中断整批，错误写入 manifest 供后续排查。
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from .api import PlatformClient, PlatformError
from .asr import ASRError, create_backend, format_timed, timeline_outline
from .audio import AudioError, analyze_wav, extract_audio, normalize_wav, sample_speech_profile
from .config import Config
from .summarize import SummarizeError, Summarizer


def _safe(name: str) -> str:
    """把课程名/标题转成安全文件名。"""
    name = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", name or "untitled")
    return name.strip().strip(".")[:80] or "untitled"


class Pipeline:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.client = PlatformClient(cfg)
        self.backend = create_backend(cfg)
        self.manifest_path = Path(cfg.output_dir) / "manifest.json"
        self.manifest = self._load_manifest()

    # ---------- 状态 ----------

    def _load_manifest(self) -> dict[str, Any]:
        if self.manifest_path.exists():
            try:
                return json.loads(self.manifest_path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                pass
        return {"lectures": {}}

    def _save_manifest(self) -> None:
        self.manifest_path.write_text(
            json.dumps(self.manifest, ensure_ascii=False, indent=1), encoding="utf-8"
        )

    def _key(self, course: str, sub_id: str | int) -> str:
        return f"{course}::{sub_id}"

    # ---------- 体检 ----------

    def check_media(self, url: str) -> dict[str, Any]:
        """转写前的可行性体检：链接是否有效、是否真的有声音。"""
        meta = self.client.check_media(url)
        if not meta.get("ok"):
            return {"usable": False, "reason": f"直链不可用: {meta}"}
        profile = sample_speech_profile(url, self.cfg)
        voiced = [p for p in profile if p.get("has_speech")]
        return {
            "usable": bool(voiced),
            "bytes": meta.get("bytes"),
            "samples": profile,
            "reason": None if voiced else "所有采样点均为静音，该录播可能没有录到声音",
        }

    # ---------- 单讲 ----------

    def process_lecture(
        self,
        url: str,
        course: str,
        sub_id: str | int,
        title: str = "",
        force: bool = False,
        summarize: bool = False,
    ) -> dict[str, Any]:
        key = self._key(course, sub_id)
        prev = self.manifest["lectures"].get(key)
        if prev and prev.get("status") == "done" and not force:
            return {"status": "skipped", "key": key}

        base = Path(self.cfg.output_dir) / _safe(f"{course}_{title or sub_id}")
        wav_raw = Path(self.cfg.work_dir) / (_safe(f"{course}_{sub_id}") + ".wav")
        wav_norm = Path(self.cfg.work_dir) / (_safe(f"{course}_{sub_id}") + "_norm.wav")

        record: dict[str, Any] = {
            "course": course,
            "sub_id": str(sub_id),
            "title": title,
            "url": url,
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        self.manifest["lectures"][key] = {**record, "status": "running"}
        self._save_manifest()

        try:
            # 1) 抽取（流式，视频不落盘）
            ex = extract_audio(url, wav_raw, self.cfg)
            record["audio_seconds"] = round(ex["seconds"], 1)

            stat = analyze_wav(wav_raw)
            if stat["peak"] <= self.cfg.silence_peak_threshold:
                raise AudioError(
                    f"音频峰值仅 {stat['peak']}，疑似该录播未录到声音"
                )

            # 2) 归一化
            if self.cfg.normalize:
                nz = normalize_wav(wav_raw, wav_norm, self.cfg)
                record["gain"] = round(nz["gain"], 2)
                src = wav_norm
            else:
                src = wav_raw

            # 3) 转写
            asr = self.backend.transcribe(src, audio_sec=ex["seconds"])
            record.update(
                {
                    "chars": asr.chars,
                    "sentences": asr.sentence_count,
                    "asr_seconds": asr.elapsed_sec,
                    "backend": asr.backend,
                }
            )

            # 4) 落盘
            base.parent.mkdir(parents=True, exist_ok=True)
            (base.with_suffix(".txt")).write_text(asr.text, encoding="utf-8")
            (Path(str(base) + "_timed.txt")).write_text(
                format_timed(asr.sentences), encoding="utf-8"
            )
            (base.with_suffix(".json")).write_text(
                json.dumps(
                    {
                        "course": course,
                        "sub_id": str(sub_id),
                        "title": title,
                        "url": url,
                        "duration_sec": ex["seconds"],
                        "backend": asr.backend,
                        "text": asr.text,
                        "sentences": asr.sentences,
                    },
                    ensure_ascii=False,
                    indent=1,
                ),
                encoding="utf-8",
            )
            outline = timeline_outline(asr.sentences)
            (Path(str(base) + "_timeline.txt")).write_text(outline, encoding="utf-8")

            # 5) 可选：调用 agi 平台生成结构化笔记
            #    总结失败不应影响逐字稿交付，因此单独捕获
            if summarize:
                try:
                    sm = Summarizer(self.cfg).summarize(asr.text, course, title)
                    header = f"# {course}" + (f" · {title}" if title else "") + "\n\n"
                    (Path(str(base) + "_notes.md")).write_text(
                        header + sm["notes"], encoding="utf-8"
                    )
                    record["notes_chars"] = sm["chars"]
                    record["notes_seconds"] = sm["elapsed_sec"]
                except SummarizeError as e:
                    record["notes_error"] = str(e)

            record["status"] = "done"
            record["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            self.manifest["lectures"][key] = record
            self._save_manifest()
            return {"status": "done", "key": key, "output": str(base)}

        except (AudioError, ASRError, PlatformError) as e:
            record["status"] = "failed"
            record["error"] = str(e)
            record["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            self.manifest["lectures"][key] = record
            self._save_manifest()
            return {"status": "failed", "key": key, "error": str(e)}
        finally:
            # 音频是中间产物，默认清理以节省空间
            wav_raw.unlink(missing_ok=True)
            wav_norm.unlink(missing_ok=True)

    # ---------- 整门课 ----------

    def process_course(
        self, course_id: str | int, force: bool = False, summarize: bool = False
    ) -> list[dict[str, Any]]:
        detail = self.client.get_course_detail(course_id)
        course_name = detail.get("title") or f"course_{course_id}"
        subs = detail.get("subs") or []
        if not subs:
            return [{"status": "failed", "error": "该课程没有讲次"}]

        results = []
        for i, sub in enumerate(subs, 1):
            sub_id = sub.get("id") or sub.get("sub_id")
            title = sub.get("sub_title") or ""
            if not sub_id:
                continue
            try:
                url = self.client.get_play_url(sub_id)
            except PlatformError as e:
                results.append(
                    {"status": "failed", "sub_id": sub_id, "title": title, "error": str(e)}
                )
                continue
            results.append(
                self.process_lecture(
                    url, course_name, sub_id, title=title, force=force, summarize=summarize
                )
            )
        return results
