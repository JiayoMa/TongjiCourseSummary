"""冒烟测试：验证模块可导入、核心纯函数行为正确。

不依赖网络与模型，可在任意环境快速运行。
    python tests/test_smoke.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.api import parse_coursedetail_url, parse_livingroom_url
from src.asr import format_timed, timeline_outline
from src.config import Config

failures = []


def check(name, cond, detail=""):
    if cond:
        print("  PASS  " + name)
    else:
        print("  FAIL  " + name + ("  " + detail if detail else ""))
        failures.append(name)


print("== Config ==")
c = Config()
check("默认 referer 自动补全", c.referer.endswith("/"), c.referer)
check("无 token 时不带 Authorization", "Authorization" not in c.auth_headers)
c2 = Config(token="abc")
check("有 token 时带 Bearer", c2.auth_headers.get("Authorization") == "Bearer abc")
check("media_headers 不含 token", "Authorization" not in c2.media_headers)
check("Tenant-Id 注入", c.auth_headers.get("Tenant-Id") == "222")

print("== URL 解析 ==")
r = parse_livingroom_url("https://p/livingroom?course_id=111&sub_id=222&tenant_code=222")
check("播放页解析", r == ("111", "222"), str(r))
check("非法链接返回 None", parse_livingroom_url("https://p/foo") is None)
check("课程页解析", parse_coursedetail_url("https://p/coursedetail?course_id=12345") == "12345")

print("== 时间戳格式化 ==")
out = format_timed([{"start": 3725000, "text": "测试"}])
check("毫秒转 HH:MM:SS", out == "[01:02:05] 测试", out)
check("空句被跳过", format_timed([{"start": 0, "text": ""}]) == "")

print("== 时间线骨架 ==")
sent = [{"start": 1000, "text": "a" * 60}, {"start": 400000, "text": "b" * 60}]
tl = timeline_outline(sent)
check("按窗口聚合产生两个节点", len(tl.splitlines()) == 2, tl)

print("== ASR 后端工厂 ==")
from src.asr import ASRError, LocalFunASR, OpenAICompatibleASR, create_backend

b_local = create_backend(Config(asr_backend="local"))
check("local 返回 LocalFunASR", isinstance(b_local, LocalFunASR), type(b_local).__name__)

b_alias = create_backend(Config(asr_backend="funasr"))
check("funasr 别名可用", isinstance(b_alias, LocalFunASR))

try:
    create_backend(Config(asr_backend="cloud", api_key=""))
    check("云端缺 key 应报错", False, "未抛异常")
except ASRError:
    check("云端缺 key 报错", True)

b_cloud = create_backend(Config(asr_backend="cloud", api_key="sk-test"))
check("cloud 返回云端后端", isinstance(b_cloud, OpenAICompatibleASR), type(b_cloud).__name__)

try:
    create_backend(Config(asr_backend="unknown"))
    check("未知后端应报错", False)
except ASRError:
    check("未知后端报错", True)

print("== TranscriptResult ==")
from src.asr import TranscriptResult

r = TranscriptResult(text="一二三", sentences=[{"start": 0, "text": "一"}], elapsed_sec=2.0, audio_sec=600.0)
check("chars 计算", r.chars == 3, str(r.chars))
check("speedup 计算", r.speedup == 300.0, str(r.speedup))
check("as_dict 字段完整", set(r.as_dict()) >= {"text", "chars", "speedup", "backend"})

print()
if failures:
    print("失败 %d 项: %s" % (len(failures), ", ".join(failures)))
    raise SystemExit(1)
print("全部通过")
