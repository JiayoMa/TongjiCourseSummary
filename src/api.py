"""平台接口封装。

注意：课程详情与播放地址接口都需要登录态（Authorization: Bearer <token>）。
视频直链本身不需要鉴权，但 CDN 会校验 User-Agent。
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import requests

from .config import Config


class PlatformError(RuntimeError):
    """接口调用失败。"""


# 不同接口的成功码不一致，统一放行
_OK_CODES = {0, 200, "0", "200", "0000"}


class PlatformClient:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.session = requests.Session()
        self.session.headers.update(cfg.auth_headers)

    # ---------- 底层 ----------

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = self.cfg.base_url.rstrip("/") + path
        try:
            r = self.session.get(url, params=params, timeout=(self.cfg.timeout_open, self.cfg.timeout_read))
        except requests.RequestException as e:
            raise PlatformError(f"请求失败: {url} -> {e}") from e

        if r.status_code == 401 or r.status_code == 403:
            raise PlatformError(
                f"鉴权失败 (HTTP {r.status_code})。请确认 token 有效且未过期。\n"
                f"接口: {path}"
            )
        if r.status_code != 200:
            raise PlatformError(f"HTTP {r.status_code}: {url}")

        try:
            return r.json()
        except ValueError as e:
            raise PlatformError(f"响应不是 JSON: {r.text[:200]}") from e

    @staticmethod
    def _unwrap(payload: dict[str, Any], what: str) -> Any:
        code = payload.get("code", payload.get("state"))
        if code not in _OK_CODES:
            msg = payload.get("msg") or payload.get("message") or payload.get("description") or ""
            raise PlatformError(f"获取{what}失败: code={code} {msg}")
        return payload.get("data")

    # ---------- 业务 ----------

    def get_course_detail(self, course_id: str | int) -> dict[str, Any]:
        """课程详情，含 subs（讲次）列表。"""
        payload = self._get(
            "/courseapi/v3/multi-search/get-course-detail", {"course_id": course_id}
        )
        data = self._unwrap(payload, "课程详情")
        if not isinstance(data, dict):
            raise PlatformError(f"课程详情结构异常: {type(data)}")
        return data

    def list_subs(self, course_id: str | int) -> list[dict[str, Any]]:
        """列出该课程全部讲次。"""
        detail = self.get_course_detail(course_id)
        subs = detail.get("subs") or detail.get("sub") or []
        if not isinstance(subs, list):
            return []
        return subs

    def get_play_url(self, sub_id: str | int) -> str:
        """取某一讲的视频直链。"""
        payload = self._get(f"/coursesourceapi/v2/course/multitask/get-sub-play-url/{sub_id}")
        data = self._unwrap(payload, "播放地址")
        if not isinstance(data, dict):
            raise PlatformError(f"播放地址结构异常: {type(data)}")

        # 优先用 playurl，其次按清晰度键取第一个可用
        url = data.get("playurl")
        if isinstance(url, str) and url.startswith("http"):
            return url
        for key in ("0", "1", "2", "3", "4"):
            cand = data.get(key)
            if isinstance(cand, str) and cand.startswith("http"):
                return cand
        raise PlatformError("播放地址为空")

    def check_media(self, url: str) -> dict[str, Any]:
        """探测视频直链可用性与大小。"""
        try:
            r = self.session.head(
                url,
                headers=self.cfg.media_headers,
                timeout=(self.cfg.timeout_open, 30),
                allow_redirects=True,
            )
        except requests.RequestException as e:
            return {"ok": False, "error": str(e)}
        size = r.headers.get("Content-Length")
        return {
            "ok": r.status_code in (200, 206),
            "status": r.status_code,
            "bytes": int(size) if size and size.isdigit() else None,
            "content_type": r.headers.get("Content-Type"),
        }


def parse_livingroom_url(url: str) -> tuple[str, str] | None:
    """从播放页 URL 解析 (course_id, sub_id)。

    形如 /livingroom?course_id=xxx&sub_id=yyy&tenant_code=222
    用于在无法调用接口时，由用户手动打开页面后回填标识。
    """
    if not url:
        return None
    q = parse_qs(urlparse(url).query)
    cid = (q.get("course_id") or [None])[0]
    sid = (q.get("sub_id") or [None])[0]
    if cid and sid:
        return cid, sid
    return None


def parse_coursedetail_url(url: str) -> str | None:
    """从课程详情页 URL 解析 course_id。"""
    if not url:
        return None
    q = parse_qs(urlparse(url).query)
    cid = (q.get("course_id") or [None])[0]
    if cid:
        return cid
    m = re.search(r"course_id=(\d+)", url)
    return m.group(1) if m else None
