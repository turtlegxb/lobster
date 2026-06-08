"""配置：读取 ClawBot 凭证 + 环境变量。

凭证由 `wechat-clawbot-cc setup` 扫码登录后写入
`~/.claude/channels/wechat/account.json`，这里直接复用 SDK 的读取逻辑。
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from wechat_clawbot.claude_channel.credentials import (
    AccountData,
    credentials_file_path,
    load_credentials,
)


@dataclass
class Settings:
    # 对外 HTTP 服务监听
    host: str
    port: int
    # 保护 /send 的 Bearer key；为空则不鉴权（仅建议本机调试时）
    api_key: str | None
    # 不带 to 字段时的默认收件人（单向推通知场景常用）
    default_target: str | None
    # token 缓存落盘路径
    token_store_path: str
    # getUpdates 单次长轮询超时（毫秒）
    longpoll_timeout_ms: int
    # context_token 新鲜度阈值（毫秒）：超过这个时长未刷新就视为可能已过期，
    # /send 直接拒绝而不是发出一条会被静默丢弃的"假成功"消息。
    # 协议未公开确切会话窗口，这里取保守默认 24h，可按需调整。
    token_ttl_ms: int


def load_settings() -> Settings:
    return Settings(
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8080")),
        api_key=os.getenv("API_KEY") or None,
        default_target=os.getenv("DEFAULT_TARGET") or None,
        token_store_path=os.getenv("TOKEN_STORE_PATH", "tokens.json"),
        longpoll_timeout_ms=int(os.getenv("LONGPOLL_TIMEOUT_MS", "35000")),
        token_ttl_ms=int(os.getenv("TOKEN_TTL_MS", str(24 * 60 * 60 * 1000))),
    )


def load_account() -> AccountData:
    """读取 ClawBot 登录凭证，缺失时给出清晰指引。"""
    acct = load_credentials()
    if acct is None or not acct.token or not acct.base_url:
        raise RuntimeError(
            "未找到 ClawBot 凭证，请先扫码登录：\n"
            "    wechat-clawbot-cc setup\n"
            f"（凭证文件应位于 {credentials_file_path()}）"
        )
    return acct
