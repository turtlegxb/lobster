"""FastAPI server：把消息转发到微信 ClawBot 渠道。

  POST /send      推送一条文本（单向通知）
  GET  /health    服务状态 / 会话是否过期
  GET  /targets   当前已捕获 token、可被推送的会话列表
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from .config import Settings, load_account, load_settings
from .poller import Poller
from .sender import SendError, SessionExpiredError, send_text
from .store import TokenStore, now_ms

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("clawbot.api")


class AppState:
    settings: Settings
    store: TokenStore
    poller: Poller


state = AppState()


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.settings = load_settings()
    acct = load_account()  # 缺凭证会在这里抛错并附带 setup 指引
    state.store = TokenStore(state.settings.token_store_path)
    state.poller = Poller(
        base_url=acct.base_url,
        token=acct.token,
        store=state.store,
        longpoll_timeout_ms=state.settings.longpoll_timeout_ms,
    )
    state.poller.start()
    logger.info("已启动，账号=%s 监听=%s:%s", acct.account_id, state.settings.host, state.settings.port)
    try:
        yield
    finally:
        await state.poller.stop()


app = FastAPI(title="WeChat ClawBot Forwarder", lifespan=lifespan)


def require_auth(authorization: str | None = Header(default=None)) -> None:
    """当配置了 API_KEY 时，校验 Bearer token。"""
    key = state.settings.api_key
    if not key:
        return
    expected = f"Bearer {key}"
    if authorization != expected:
        raise HTTPException(status_code=401, detail="unauthorized")


class SendRequest(BaseModel):
    text: str = Field(..., min_length=1, description="要发送的文本")
    to: str | None = Field(
        default=None,
        description="收件人 user_id（如 user@im.wechat）；省略则用 DEFAULT_TARGET",
    )


class SendResponse(BaseModel):
    ok: bool
    client_id: str
    to: str


@app.get("/health")
async def health() -> dict:
    return {
        "ok": True,
        "session_expired": state.poller.session_expired,
        "known_targets": len(state.store.all()),
    }


@app.get("/targets")
async def targets() -> dict:
    ttl = state.settings.token_ttl_ms
    now = now_ms()
    return {
        uid: {
            "last_seen_ms": e.last_seen_ms,
            "age_ms": now - e.last_seen_ms,
            "stale": (now - e.last_seen_ms) > ttl,
        }
        for uid, e in state.store.all().items()
    }


@app.post("/send", response_model=SendResponse, dependencies=[Depends(require_auth)])
async def send(req: SendRequest) -> SendResponse:
    to = req.to or state.settings.default_target
    if not to:
        raise HTTPException(
            status_code=400,
            detail="缺少收件人：请在请求体里带 to，或设置 DEFAULT_TARGET 环境变量",
        )

    entry = state.store.get(to)
    if entry is None:
        raise HTTPException(
            status_code=409,
            detail=(
                f"尚无 {to} 的 context_token：请先让对方用微信给「微信ClawBot」"
                "发一条消息（会话过期后也需重新发一条来刷新）"
            ),
        )

    age_ms = now_ms() - entry.last_seen_ms
    if age_ms > state.settings.token_ttl_ms:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{to} 的 context_token 已超过 {state.settings.token_ttl_ms} ms 未刷新"
                f"（距上次 {age_ms} ms），可能已过期。直接发送大概率会被微信静默丢弃，"
                "请让对方给「微信ClawBot」重发一条消息后再试。"
            ),
        )

    if state.poller.session_expired:
        raise HTTPException(
            status_code=503,
            detail="ClawBot 会话已过期，请重新登录：wechat-clawbot-cc setup",
        )

    try:
        client_id = await send_text(
            base_url=state.poller.base_url,
            token=state.poller.token,
            to_user_id=to,
            context_token=entry.context_token,
            text=req.text,
        )
    except SessionExpiredError:
        # 发送时才发现会话过期：标记并尝试热加载新凭证，提示客户端稍后重试
        state.poller.session_expired = True
        state.poller.reload_credentials()
        raise HTTPException(
            status_code=503,
            detail="ClawBot 会话已过期，请重新登录：wechat-clawbot-cc setup",
        )
    except SendError as e:
        raise HTTPException(status_code=502, detail=str(e))

    return SendResponse(ok=True, client_id=client_id, to=to)
