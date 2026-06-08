"""后台长轮询：不断调用 getUpdates，从入站消息里捕获 context_token。

getUpdates 是服务端 hold ~35s 的长轮询，返回里带一个游标 get_updates_buf，
下次请求要带上它继续。errcode -14 表示会话过期，需要重新扫码登录。
"""

from __future__ import annotations

import asyncio
import logging

from wechat_clawbot.api.client import get_updates

from .config import load_account
from .store import TokenStore, now_ms

logger = logging.getLogger("clawbot.poller")

SESSION_EXPIRED = -14


class Poller:
    def __init__(
        self,
        base_url: str,
        token: str,
        store: TokenStore,
        longpoll_timeout_ms: int,
    ) -> None:
        # token/base_url 是会话凭证，可能在重新 setup 后变化，由本类作为唯一权威来源。
        self.base_url = base_url
        self.token = token
        self._store = store
        self._timeout_ms = longpoll_timeout_ms
        self._buf = ""
        self._task: asyncio.Task | None = None
        # 暴露给 /health：会话是否已过期
        self.session_expired = False

    def reload_credentials(self) -> bool:
        """从磁盘重新读取凭证（重新 setup 后会变）。token 变化则热替换并返回 True。"""
        try:
            acct = load_account()
        except RuntimeError:
            return False
        if acct.token and acct.token != self.token:
            self.token = acct.token
            self.base_url = acct.base_url
            self._buf = ""  # 新会话，旧游标失效
            self.session_expired = False
            logger.info("已热加载新凭证，account=%s", acct.account_id)
            return True
        return False

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="clawbot-poller")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        backoff = 1.0
        while True:
            try:
                resp = await get_updates(
                    base_url=self.base_url,
                    token=self.token,
                    get_updates_buf=self._buf,
                    timeout_ms=self._timeout_ms,
                )
                backoff = 1.0  # 成功一次就复位退避

                if resp.errcode == SESSION_EXPIRED:
                    # 先尝试热加载磁盘上的新凭证（用户可能已重新 setup）
                    if self.reload_credentials():
                        continue
                    if not self.session_expired:
                        logger.error(
                            "会话已过期 (errcode -14)，请重新登录: wechat-clawbot-cc setup"
                        )
                    self.session_expired = True
                    await asyncio.sleep(30)
                    continue
                self.session_expired = False

                if resp.get_updates_buf:
                    self._buf = resp.get_updates_buf

                for msg in resp.msgs or []:
                    if msg.from_user_id and msg.context_token:
                        self._store.update(
                            msg.from_user_id, msg.context_token, now_ms()
                        )
                        logger.info("已捕获 token: %s", msg.from_user_id)

            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 长轮询要扛住任何瞬时错误
                logger.exception("getUpdates 出错，%.1fs 后重试", backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60.0)
