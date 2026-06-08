"""发消息：把文本封装成 iLink 要求的完整结构并投递。

SDK 自带的 `send_message` 会丢弃响应体，无法识别 errcode（-14 会话过期是
HTTP 200 + body 里的 errcode）。这里走底层 `_api_post_fetch` 自己解析响应，
以便在发送路径上识别会话过期。
"""

from __future__ import annotations

import json
import uuid

from wechat_clawbot.api import client as _c
from wechat_clawbot.api.types import (
    MessageItem,
    MessageItemType,
    MessageState,
    MessageType,
    SendMessageReq,
    TextItem,
    WeixinMessage,
)

SESSION_EXPIRED = -14


class SessionExpiredError(RuntimeError):
    """发送时服务端返回 errcode -14，登录会话已失效。"""


class SendError(RuntimeError):
    """发送时服务端返回了其它非零 errcode。"""

    def __init__(self, errcode: int, errmsg: str | None) -> None:
        super().__init__(f"sendMessage 失败 errcode={errcode} errmsg={errmsg}")
        self.errcode = errcode
        self.errmsg = errmsg


def _build_body(to_user_id: str, context_token: str, text: str, client_id: str) -> dict:
    req = SendMessageReq(
        msg=WeixinMessage(
            to_user_id=to_user_id,
            client_id=client_id,
            message_type=MessageType.BOT,
            message_state=MessageState.FINISH,
            item_list=[
                MessageItem(type=MessageItemType.TEXT, text_item=TextItem(text=text))
            ],
            context_token=context_token,
        )
    )
    body_dict = _c._dataclass_to_dict(req)
    body_dict["base_info"] = _c._build_base_info()
    return body_dict


async def send_text(
    base_url: str,
    token: str,
    to_user_id: str,
    context_token: str,
    text: str,
) -> str:
    """向某个会话发送一条文本，返回本次消息的 client_id。

    raises:
        SessionExpiredError: errcode == -14，需重新登录。
        SendError: 其它非零 errcode。
        wechat_clawbot.api.client.ApiHttpError: HTTP >= 400。
    """
    client_id = uuid.uuid4().hex
    body = _build_body(to_user_id, context_token, text, client_id)
    raw = await _c._api_post_fetch(
        base_url=base_url,
        endpoint="ilink/bot/sendmessage",
        body=json.dumps(body),
        token=token,
        timeout_ms=_c.DEFAULT_API_TIMEOUT_MS,
        label="sendMessage",
    )

    # 响应体里可能带 errcode/ret；-14 = 会话过期。解析失败则视为成功（兼容空响应）。
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        data = {}
    errcode = data.get("errcode", data.get("ret", 0)) or 0
    if errcode == SESSION_EXPIRED:
        raise SessionExpiredError()
    if errcode:
        raise SendError(errcode, data.get("errmsg"))

    return client_id
