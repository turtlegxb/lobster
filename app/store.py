"""per-user 的 context_token 缓存。

iLink 协议规定：每条出站消息都必须带上对方**最近一条入站消息**里的
context_token，否则会被静默丢弃（HTTP 200 但不投递）。所以发消息前，
对方必须先私聊过 ClawBot，我们在长轮询里把 token 记下来。

token 会随会话过期失效（errcode -14），届时需要对方重新发消息刷新。
落盘是为了进程重启后还能命中最近一次会话的 token。
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from dataclasses import asdict, dataclass


@dataclass
class TokenEntry:
    context_token: str
    last_seen_ms: int


class TokenStore:
    def __init__(self, path: str) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._data: dict[str, TokenEntry] = {}
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(open(self._path, encoding="utf-8").read())
            self._data = {
                uid: TokenEntry(**entry) for uid, entry in raw.items()
            }
        except (FileNotFoundError, json.JSONDecodeError, TypeError, OSError):
            self._data = {}

    def _flush_locked(self) -> None:
        payload = {uid: asdict(e) for uid, e in self._data.items()}
        content = json.dumps(payload, ensure_ascii=False, indent=2)
        dir_ = os.path.dirname(os.path.abspath(self._path)) or "."
        fd, tmp = tempfile.mkstemp(dir=dir_, suffix=".tmp")
        try:
            os.write(fd, content.encode("utf-8"))
            os.close(fd)
            os.replace(tmp, self._path)
        except BaseException:
            os.close(fd) if fd >= 0 else None
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def update(self, user_id: str, context_token: str, seen_ms: int) -> None:
        if not user_id or not context_token:
            return
        with self._lock:
            self._data[user_id] = TokenEntry(context_token, seen_ms)
            self._flush_locked()

    def get(self, user_id: str) -> TokenEntry | None:
        with self._lock:
            return self._data.get(user_id)

    def all(self) -> dict[str, TokenEntry]:
        with self._lock:
            return dict(self._data)


def now_ms() -> int:
    return int(time.time() * 1000)
