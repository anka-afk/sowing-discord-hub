# sowing-discord-hub Backend (`hub-backend`)

FastAPI + SQLite (WAL) + Cloudflare R2 / Local Storage backend implementing Schema v1.0 for AstrBot Sowing Discord v2.

For the shared development environment, test commands, leaderboard, review roles and opt-in MP4 settings, see the [repository guide](../README.md). Paths below assume a separate virtual environment inside this directory.

## Quick Start (Local Development)

```powershell
# 1. Copy example env
copy .env.example .env

# 2. Run API server (uses local SQLite + local media storage by default)
.\.venv\Scripts\uvicorn.exe app.main:app --reload --host 0.0.0.0 --port 8000
```

- **Default Dev Admin**: `admin` / `admin123456` (seeded automatically on startup when `admins` table is empty; override via `ADMIN_USERNAME` and `ADMIN_PASSWORD`).
- **API Docs**: `http://localhost:8000/docs`
- **Health Check**: `GET /healthz`

## 众审接口

参与流程和部署注意事项见[开放社区众审](../README.md#开放社区众审)。以下路径均以 `/api/v1` 开头。众审请求和勾选众审的投稿需携带同一浏览器的 Cookie，前端使用 `credentials: 'include'`。请勿将票据或 Cookie 写入 URL 和日志。

| 请求 | 作用 |
| --- | --- |
| `POST /submissions` | 可选布尔字段 `crowd_review` 默认 false。响应的同名字段表示实际是否进入众审池。 |
| `GET /crowd/me` | 获取或建立匿名身份，返回积分、权重、命中率、暂停状态和匿名贡献榜。 |
| `POST /crowd/next` | 全量模式发送 `{"rich":true}` 获取包括媒体的派单，旧客户端发送 `{}` 仅接收文本。派单十分钟有效。 |
| `POST /crowd/media` | 仅接受当前派单的 `ticket` 和附件序号 `slot`，凭原 Cookie 与网络读取，禁止缓存。通过或拒绝前需加载全部附件。 |
| `POST /crowd/vote` | 只接收 `ticket`、`decision`，后者为 `approve`、`reject`、`risk`、`skip` 之一。无效或过期的派单返回 409。 |
| `GET /crowd/submissions` | 查询本浏览器的众审投稿及申诉资格，支持 offset。 |
| `POST /crowd/submissions/{item_id}/appeal` | 申请人工复核，审核轮次递增，原轮次不能再投票。 |
| `GET /admin/crowd/members` | 超级管理员查询审史员，可按 item_id 查看该稿的投票人。 |
| `POST /admin/crowd/members/{alias}` | 超级管理员提交布尔字段 `banned`，暂停或恢复该匿名身份的投票资格。 |

## Scheduled Cleanup Job

Withdraws approved short videos after 30 days without playback. Deletes media blobs of `rejected` items after 7 days (and stale unreviewed `pending` items after 21 days) while preserving `sha256` and `phash` hashes to prevent re-submissions:

```powershell
.\.venv\Scripts\python.exe -m app.jobs
```

## Running Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
