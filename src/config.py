"""配置管理。

所有敏感信息（token、内网地址）通过配置文件或环境变量注入，
代码中不硬编码任何凭据。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # 允许在未装 pyyaml 时用纯环境变量模式运行
    yaml = None


DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@dataclass
class Config:
    """运行配置。"""

    # 平台接入
    base_url: str = "https://look.tongji.edu.cn"
    tenant_id: str = "222"
    token: str = ""

    # 网络
    user_agent: str = DEFAULT_UA
    referer: str = ""
    timeout_open: int = 20
    timeout_read: int = 60

    # 音频处理
    sample_rate: int = 16000
    normalize: bool = True
    max_gain: float = 4.0
    target_peak_ratio: float = 0.85
    silence_peak_threshold: int = 1000

    # ASR
    asr_backend: str = "local"  # local=本地FunASR(需GPU) / cloud=OpenAI兼容接口
    asr_model: str = "paraformer-zh"
    vad_model: str = "fsmn-vad"
    punc_model: str = "ct-punc"
    device: str = "cuda:0"
    batch_size_s: int = 300
    hotwords: str = ""

    # 云端后端（asr_backend=cloud 时生效）
    api_base: str = "https://api.openai.com/v1"
    api_key: str = ""
    api_model: str = "whisper-1"
    cloud_chunk_sec: int = 600  # 切片时长，需保证单片 < 服务商大小限制

    # 课程总结（对接同济 AI 服务平台，OpenAI 兼容）
    agi_base: str = "https://agi.tongji.edu.cn/v1"
    agi_api_key: str = ""
    agi_model: str = "DeepSeek-V4.1-Flash"
    # 思考型模型会先消耗 reasoning token，给少了会导致正文为空
    agi_max_tokens: int = 16000

    # 目录
    output_dir: Path = field(default_factory=lambda: Path("out"))
    work_dir: Path = field(default_factory=lambda: Path("work"))

    def __post_init__(self) -> None:
        if not self.referer:
            self.referer = self.base_url + "/"
        self.output_dir = Path(self.output_dir)
        self.work_dir = Path(self.work_dir)

    @property
    def auth_headers(self) -> dict[str, str]:
        """平台接口所需的鉴权头。"""
        headers = {"User-Agent": self.user_agent, "Referer": self.referer}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if self.tenant_id:
            headers["Tenant-Id"] = str(self.tenant_id)
        return headers

    @property
    def media_headers(self) -> dict[str, str]:
        """视频直链所需的头（该链路不需要 token，但 CDN 会校验 UA）。"""
        return {"User-Agent": self.user_agent, "Referer": self.referer}

    def ensure_dirs(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.work_dir.mkdir(parents=True, exist_ok=True)


def _env(name: str, default: Any = None) -> Any:
    v = os.environ.get(name)
    return default if v is None or v == "" else v


def load_config(path: str | Path | None = None) -> Config:
    """加载配置。

    优先级：显式参数 > 配置文件 > 环境变量 > 默认值。
    环境变量：TCS_BASE_URL / TCS_TENANT_ID / TCS_TOKEN / TCS_OUTPUT_DIR 等。
    """
    data: dict[str, Any] = {}

    if path is None:
        for cand in ("config.yaml", "config.yml"):
            if Path(cand).exists():
                path = cand
                break

    if path and Path(path).exists():
        if yaml is None:
            raise RuntimeError("读取配置文件需要 pyyaml: pip install pyyaml")
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

    # 环境变量覆盖
    env_map = {
        "base_url": "TCS_BASE_URL",
        "tenant_id": "TCS_TENANT_ID",
        "token": "TCS_TOKEN",
        "output_dir": "TCS_OUTPUT_DIR",
        "work_dir": "TCS_WORK_DIR",
        "device": "TCS_DEVICE",
        "asr_model": "TCS_ASR_MODEL",
        "hotwords": "TCS_HOTWORDS",
        "asr_backend": "TCS_ASR_BACKEND",
        "api_base": "TCS_API_BASE",
        "api_key": "TCS_API_KEY",
        "api_model": "TCS_API_MODEL",
        "agi_base": "TCS_AGI_BASE",
        "agi_api_key": "TCS_AGI_KEY",
        "agi_model": "TCS_AGI_MODEL",
    }
    for key, env_name in env_map.items():
        val = _env(env_name)
        if val is not None:
            data[key] = val

    known = {f for f in Config.__dataclass_fields__}  # type: ignore[attr-defined]
    data = {k: v for k, v in data.items() if k in known}

    cfg = Config(**data)
    cfg.ensure_dirs()
    return cfg
