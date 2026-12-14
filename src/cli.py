"""命令行入口。

用法示例：
    python -m src.cli probe  <视频直链>
    python -m src.cli lecture <视频直链> --course 课程名 --title 第1讲
    python -m src.cli course  <course_id>
    python -m src.cli transcribe <本地wav>

也可用安装后的命令：tcs <子命令>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .api import PlatformClient, PlatformError, parse_livingroom_url
from .asr import ASRError, create_backend, format_timed, timeline_outline
from .audio import AudioError, analyze_wav, extract_audio, normalize_wav
from .config import load_config
from .pipeline import Pipeline
from .summarize import SummarizeError


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1))


def cmd_probe(args, cfg) -> int:
    p = Pipeline(cfg)
    if args.url:
        url = args.url
    else:
        parsed = parse_livingroom_url(args.page)
        if not parsed:
            print("无法从页面链接解析出 course_id / sub_id，请直接给 --url", file=sys.stderr)
            return 2
        _, sub_id = parsed
        url = PlatformClient(cfg).get_play_url(sub_id)
        print("解析到直链:", url)

    info = PlatformClient(cfg)
    meta = info.check_media(url)
    print("直链状态:", meta)
    result = p.check_media(url)
    _print(result)
    return 0 if result["usable"] else 1


def cmd_lecture(args, cfg) -> int:
    p = Pipeline(cfg)
    if args.url:
        url = args.url
    else:
        parsed = parse_livingroom_url(args.page)
        if not parsed:
            print("无法解析页面链接，请给 --url", file=sys.stderr)
            return 2
        _, sub_id = parsed
        url = PlatformClient(cfg).get_play_url(sub_id)

    res = p.process_lecture(
        url,
        args.course,
        args.sub_id or "0",
        title=args.title,
        force=args.force,
        summarize=args.summarize,
    )
    _print(res)
    return 0 if res.get("status") in ("done", "skipped") else 1


def cmd_course(args, cfg) -> int:
    p = Pipeline(cfg)
    results = p.process_course(args.course_id, force=args.force, summarize=args.summarize)
    done = sum(1 for r in results if r.get("status") == "done")
    skipped = sum(1 for r in results if r.get("status") == "skipped")
    failed = [r for r in results if r.get("status") == "failed"]
    print(f"\n完成 {done} | 跳过 {skipped} | 失败 {len(failed)}")
    for f in failed:
        print("  失败:", f.get("title") or f.get("sub_id"), "->", f.get("error"))
    return 0 if not failed else 1


def cmd_transcribe(args, cfg) -> int:
    wav = Path(args.wav)
    if not wav.exists():
        print(f"文件不存在: {wav}", file=sys.stderr)
        return 2
    stat = analyze_wav(wav)
    print("音频:", stat)
    src = wav
    if cfg.normalize and stat["peak"] < 10000:
        src = wav.with_name(wav.stem + "_norm.wav")
        nz = normalize_wav(wav, src, cfg)
        print("归一化:", nz)
    asr = create_backend(cfg).transcribe(src, audio_sec=stat["seconds"])
    print(
        f"\n{asr.chars} 字 / {asr.sentence_count} 句 / {asr.elapsed_sec}s"
        f" | 后端 {asr.backend}"
    )
    if args.outline:
        print("\n" + timeline_outline(asr.sentences))
    elif args.timed:
        print("\n" + format_timed(asr.sentences)[:3000])
    else:
        print("\n" + asr.text[:2000])
    if args.save:
        Path(args.save).write_text(asr.text, encoding="utf-8")
        print("\n已保存:", args.save)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tcs", description="录播课转文字与结构化")
    ap.add_argument("--config", help="配置文件路径（默认 config.yaml）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("probe", help="体检：链接是否可用、是否真的有声音")
    p1.add_argument("url", nargs="?", help="视频直链")
    p1.add_argument("--page", help="或给出播放页链接，自动取直链")
    p1.set_defaults(func=cmd_probe)

    p2 = sub.add_parser("lecture", help="处理单讲")
    p2.add_argument("url", nargs="?", help="视频直链")
    p2.add_argument("--page", help="或给出播放页链接")
    p2.add_argument("--course", required=True, help="课程名（用于命名输出）")
    p2.add_argument("--title", default="", help="讲次标题")
    p2.add_argument("--sub-id", default="", help="讲次 ID")
    p2.add_argument("--force", action="store_true", help="已完成的也重跑")
    p2.add_argument(
        "--summarize", action="store_true", help="额外调用 agi 平台生成结构化笔记"
    )
    p2.set_defaults(func=cmd_lecture)

    p3 = sub.add_parser("course", help="处理整门课（需 token）")
    p3.add_argument("course_id")
    p3.add_argument("--force", action="store_true")
    p3.add_argument(
        "--summarize", action="store_true", help="额外调用 agi 平台生成结构化笔记"
    )
    p3.set_defaults(func=cmd_course)

    p4 = sub.add_parser("transcribe", help="转写本地音频")
    p4.add_argument("wav")
    p4.add_argument("--timed", action="store_true", help="输出带时间戳文本")
    p4.add_argument("--outline", action="store_true", help="输出时间线骨架")
    p4.add_argument("--save", help="保存纯文本到指定路径")
    p4.set_defaults(func=cmd_transcribe)

    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config(args.config)
    try:
        return args.func(args, cfg)
    except (PlatformError, AudioError, ASRError, SummarizeError) as e:
        print(f"错误: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
