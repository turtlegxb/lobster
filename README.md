# WeChat ClawBot Forwarder

一个薄层 FastAPI server，把消息通过微信官方 **ClawBot（iLink 协议）** 渠道转发到微信。
基于 [`wechat-clawbot`](https://pypi.org/project/wechat-clawbot/) SDK，**无需部署 OpenClaw**。

## ⚠️ 一个绕不开的约束

ClawBot 的发消息接口强制要求 `context_token`，而它**只能从对方发来的入站消息里获取**。因此：

- **不能**凭空给任意微信用户主动推消息。
- 只能在「对方先私聊过 ClawBot、且会话未过期」的前提下，往该会话推消息。
- 本服务后台跑长轮询 `getUpdates`，自动捕获并缓存每个用户最近的 `context_token`；
  你只要让目标用户先给「微信ClawBot」发一句话，之后就能通过 `POST /send` 推消息。
- 会话过期（errcode `-14`）后，需对方重新发一条消息刷新 token；若整个登录失效则需重新 `setup`。

## 安装

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## 一次性登录（拿 bot token）

```bash
wechat-clawbot-cc setup     # 终端显示二维码，用微信扫码绑定「微信ClawBot」
```

凭证保存在 `~/.claude/channels/wechat/account.json`，server 启动时自动读取。

## 运行

```bash
export API_KEY=your-secret            # 保护 /send（可选，强烈建议）
export DEFAULT_TARGET=user@im.wechat  # 不带 to 字段时的默认收件人（可选）
uvicorn app.main:app --host 127.0.0.1 --port 8080
```

## 接口

| 方法 | 路径       | 说明 |
|------|------------|------|
| POST | `/send`    | 推送一条文本，body `{"text": "...", "to": "user@im.wechat"}`，`to` 可省略用 `DEFAULT_TARGET` |
| GET  | `/health`  | 服务状态、会话是否过期、已知收件人数 |
| GET  | `/targets` | 当前已捕获 token、可推送的会话列表 |

推送示例：

```bash
curl -X POST http://127.0.0.1:8080/send \
  -H "Authorization: Bearer your-secret" \
  -H "Content-Type: application/json" \
  -d '{"text": "部署完成 ✅", "to": "user@im.wechat"}'
```

- 目标还没发过消息（无 token）→ `409`，detail 提示让对方先发一句话。
- 缺 `to` 且未设 `DEFAULT_TARGET` → `400`。
- 会话过期 → `503`，提示重新 `setup`。

## 环境变量

| 变量 | 默认 | 说明 |
|------|------|------|
| `HOST` / `PORT` | `127.0.0.1` / `8080` | 监听地址（注意 uvicorn 命令行参数会覆盖业务侧的用途，监听以 uvicorn 为准） |
| `API_KEY` | 空 | 设了则 `/send` 需 `Authorization: Bearer <API_KEY>` |
| `DEFAULT_TARGET` | 空 | 默认收件人 user_id |
| `TOKEN_STORE_PATH` | `tokens.json` | token 缓存落盘路径 |
| `TOKEN_TTL_MS` | `86400000`（24h） | context_token 新鲜度阈值；超过则 `/send` 直接返回 409，避免静默丢弃的"假成功" |
| `LONGPOLL_TIMEOUT_MS` | `35000` | 单次长轮询超时 |

## 结构

```
app/
  config.py   读取凭证 + 环境变量
  store.py    per-user context_token 缓存（内存 + 落盘）
  poller.py   后台 getUpdates 长轮询，捕获 token、处理会话过期
  sender.py   封装 sendmessage
  main.py     FastAPI 接口 + 生命周期
```
