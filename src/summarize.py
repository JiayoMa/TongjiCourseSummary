"""课程总结：把逐字稿变成结构化笔记。

对接同济 AI 服务平台（agi.tongji.edu.cn，OpenAI 兼容接口）。

两个实测得出的关键约束，改代码前请先看：

1. **reasoning 会吃掉 token 预算**。DeepSeek-V4.1-Flash 是思考型模型，
   实测 max_tokens=4000 时 4000 全用于 reasoning，content 返回空字符串。
   因此默认给到 16000，并在 content 为空时明确报错而不是静默返回空笔记。

2. **长课可能超上下文**。单讲 2 小时约 2.5 万字（1.4 万 token），1M 上下文
   绰绰有余；但若把整门课拼一起，需按讲次分别总结后再归并。
"""

from __future__ import annotations

import time
from typing import Any

from .config import Config


class SummarizeError(RuntimeError):
    """总结失败。"""


SYSTEM_PROMPT = (
    "你是严谨的学术助手，擅长把口语化的课堂录音整理成结构化笔记。"
    "你会忽略口语重复与语气词，并主动纠正语音识别造成的专业术语错误。"
)

USER_TEMPLATE = """下面是一门课程某节课的完整语音转写稿。转写稿有口语重复、语气词和少量识别错误，请忽略这些噪音。

请输出一份结构化课程笔记，要求：

1. 先用 3-5 句话给出课程概要，说明这节课讲了什么、核心论点是什么
2. 按讲解逻辑梳理知识结构，用二级/三级标题分层
3. 保留老师举的具体例子（例子往往比定义更有信息量）
4. 标出被重点强调的内容（老师说"最重要的是""大家注意"之类）
5. 最后列出关键术语表；若转写稿中有明显的专业术语谐音误识，在术语表中给出正确写法

直接输出笔记正文，不要复述我的要求，不要加"以下是笔记"之类的开场白。

课程：{course}
讲次：{title}

转写稿如下：

{transcript}
"""


class Summarizer:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        if not cfg.agi_api_key:
            raise SummarizeError(
                "未配置 agi_api_key。请在 config.yaml 填写，"
                "或设置环境变量 TCS_AGI_KEY。\n"
                "获取方式：登录 agi.tongji.edu.cn → 订阅计划 → 我的 API Key → 创建"
            )

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        import requests

        url = self.cfg.agi_base.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": "Bearer " + self.cfg.agi_api_key,
            "Content-Type": "application/json",
        }
        try:
            r = requests.post(
                url, json=payload, headers=headers, timeout=(self.cfg.timeout_open, 300)
            )
        except requests.RequestException as e:
            raise SummarizeError(f"请求失败: {e}") from e

        if r.status_code == 401 or r.status_code == 403:
            raise SummarizeError("鉴权失败：agi_api_key 无效或已停用")
        if r.status_code != 200:
            raise SummarizeError(f"HTTP {r.status_code}: {r.text[:300]}")
        try:
            return r.json()
        except ValueError as e:
            raise SummarizeError(f"响应不是 JSON: {r.text[:200]}") from e

    def summarize(self, transcript: str, course: str = "", title: str = "") -> dict[str, Any]:
        """把逐字稿转成结构化笔记。"""
        transcript = (transcript or "").strip()
        if len(transcript) < 200:
            raise SummarizeError(
                f"逐字稿过短（{len(transcript)} 字），可能转写失败，不值得总结"
            )

        prompt = USER_TEMPLATE.format(
            course=course or "未命名课程",
            title=title or "",
            transcript=transcript,
        )
        payload = {
            "model": self.cfg.agi_model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": self.cfg.agi_max_tokens,
            "temperature": 0.3,
        }

        t0 = time.time()
        body = self._post(payload)
        elapsed = time.time() - t0

        choices = body.get("choices") or []
        if not choices:
            raise SummarizeError(f"响应无 choices: {str(body)[:200]}")

        message = choices[0].get("message") or {}
        content = (message.get("content") or "").strip()
        usage = body.get("usage") or {}

        if not content:
            # 最可能的原因：思考型模型把 token 预算全用在 reasoning 上了
            reasoning_tokens = (usage.get("completion_tokens_details") or {}).get(
                "reasoning_tokens"
            )
            hint = ""
            if reasoning_tokens:
                hint = (
                    f"\n模型消耗了 {reasoning_tokens} 个 reasoning token 但未产出正文，"
                    f"当前 max_tokens={self.cfg.agi_max_tokens} 不足。"
                    "请调大 agi_max_tokens（建议 16000 以上）。"
                )
            raise SummarizeError("总结返回空内容。" + hint)

        return {
            "notes": content,
            "chars": len(content),
            "elapsed_sec": round(elapsed, 1),
            "usage": usage,
            "model": body.get("model") or self.cfg.agi_model,
        }
