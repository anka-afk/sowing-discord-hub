# Sowing Discord Hub（搬史自动化 2.0 中心站）

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

配套 [astrbot_sowing_discord v2](https://github.com/anka-afk/astrbot_sowing_discord) 的中心化公益内容站、极速人工审核台与单官方号投稿群初筛采集器。

- **前端网站 & 键盘流审核台（推荐域名）**：`https://banshi.ankaanka.org`（Cloudflare Pages）
- **后端 API（推荐域名）**：`https://banshi-api.ankaanka.org`（免费 Cloudflare Tunnel / 1C2G VPS + Caddy）
- **R2 公开图床 CDN（推荐域名）**：`https://cdn.banshi.ankaanka.org`（Cloudflare R2，0 出站流量费）
- **原发布页保留不变**：`https://sowingdiscord.ankaanka.org`

> 完整架构设计与冻结契约（JSON Schema v1.0、REST API、数据库表结构、熔断机制）见 [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md)。

---

## 目录结构

```text
sowing-discord-hub/
├── hub-backend/    # FastAPI + SQLite(WAL) + Litestream + R2/Local + Caddy 一键 HTTPS + 多管理员 CLI
├── hub-web/        # Vue 3 + TypeScript + Vite SPA（广场、投稿、键盘流审核台 + 浏览器 Canvas 1080×1920 高清切片）
├── collector/      # 独立单官方号 OneBot v11 WS 投稿群初筛采集器（AC 自动机 + pHash + HMAC + 3层递归套娃）
└── tests/e2e/      # 跨仓库全链路端到端集成测试（联动 astrbot_sowing_discord@main）
```

---

## 本地开发与验收

将本仓库与 `astrbot_sowing_discord` 插件仓库放在同一父目录。也可以设置 `SOWING_PLUGIN_DIR` 指向插件仓库根目录。两者共同使用新版短视频协议，合并时先更新插件主分支，Hub CI 会检出插件的 `main`。

使用 Python 3.12、Node.js 22。完整视频测试还需在 PATH 中安装带 libx264 的 FFmpeg 和 ffprobe。下列命令在本仓库根目录的 PowerShell 运行，测试数据库与媒体放在临时目录。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r hub-backend/requirements.txt -r collector/requirements.txt aiohttp
npm --prefix hub-web ci
npm --prefix hub-web test
npm --prefix hub-web run build
Push-Location hub-backend
..\.venv\Scripts\python.exe -m pytest -q -rs
Pop-Location
Push-Location collector
..\.venv\Scripts\python.exe -m pytest -q -rs
Pop-Location
.\.venv\Scripts\python.exe -m pytest tests/e2e -q -rs
```

## 开放社区众审

官方站使用全量模式。下文的主动勾选流程适用于保留默认配置的自建站。

设置 `CROWD_ALL_SUBMISSIONS=true` 且开启众审后，启动时会自动登记全部尚未进入众审的初审稿。网页、插件、采集器的新投稿与众审记录一同入库，不再要求勾选。历史票数、仲裁、已结案和复核稿不变。关闭开关后恢复默认派单范围，众审记录仍然保留。

- 网页投稿前会提示社区成员可预览正文、标签和附件。图片、GIF 中的个人信息需要投稿人提前移除。系统隐藏来源、消息 ID、署名与聊天原昵称，隐藏可疑文字后仍有内容的稿件可以参与投票，原稿交管理员终审。若没有可判断的内容则直接转人工。
- 审稿人只能在派单有效期内查看该稿附件。文字、图片、GIF 及其混合稿满足投票条件可自动结案。聊天记录投票后由管理员确认脱敏和切片，视频交人工终审。外链只展示来源站点、标题与已上传的封面。
- 存量稿没有历史浏览器凭据，系统尽可能按已有网页投稿来源摘要阻止自审。插件与采集器身份不能对应实际浏览器用户，无法完全识别自审，也无法从网页申诉入口关联这些稿件。

访问 `/crowd` 即可参与，无需注册、申请或考试。众审与发布后的点赞、点踩、举报相互独立。众审通过后仍适用原有举报熔断和人工复核。

1. **投稿**　在 `/submit` 选择「纯文本 / 段子」，不填写署名，主动勾选「允许社区众审」。系统只把通过隐私初筛的匿名文字新稿放入众审池。勾选前请从标题、正文、标签中移除个人信息，规则筛查无法识别所有隐私。未勾选、疑似敏感、带署名、媒体、聊天记录、机器人与采集器投稿以及历史存量稿件继续由管理员处理。
2. **审稿**　点击「随机领取一条」后，十分钟内可以投通过票、拒绝票、标记风险或跳过。领取不会展示投稿人、稿件编号或其他人的票数。每人同时只领一稿，刷新不换稿，跳过后不再领到同一稿。遇到隐私或违规风险请立即转交管理员。
3. **结案**　三票意见一致且投票时的权重合计达到 3 才能自动通过或拒绝。三票存在分歧、总权重不足或未开启自动结案时转人工仲裁。任意一张风险票立即停止派单。管理员可随时在审核台接管，过期票据不能覆盖已经作出的决定。
4. **申诉**　投稿者使用原浏览器打开 `/crowd#appeals`，可在众审自动拒稿后七天内申请一次人工复核。审核台「复核」中可处理申诉，改判同步重算信誉。超级管理员可在「审计」中按投稿 ID 查看匿名投票记录、暂停或恢复投票资格。暂停时该身份已投票的未结案稿件转人工，仍允许查询本人的投稿及申诉。

有效通过票和拒绝票与最终结论一致记 2 分，不一致扣 1 分，积分最低 0。初始权重为 1，每次一致增加 0.1、不一致减少 0.1，按累计净次数计算并限制在 0.5 到 1.5 之间。风险和跳过都不计分。个人荣誉称号与匿名贡献榜不授予管理员权限。

### 部署与运行

- 后端 `CAPABILITY_CROWD_REVIEW=true` 开启众审，`CROWD_AUTO_RESOLVE=true` 开启自动结案，两个开关默认开启。若希望先观察投票效果，可将第二项设为 `false`，所有稿件继续由人工决策。关闭首项将停止新的众审投稿、派单、投票及前台申诉，待处理稿件仍在审核台。启动时自动新增众审表与索引，不回填旧投稿。升级前备份数据库和配置。
- 生产环境将 `WEB_BASE_URL` 与 `API_BASE_URL` 配成 HTTPS 同站域名，例如 `https://banshi.ankaanka.org` 和 `https://banshi-api.ankaanka.org`。跨源请求只对明确配置的可信来源接受凭据。不要在 CDN 缓存 `/api/v1/crowd/*`、审核台或投稿响应。前端通过 `/api/v1/meta` 判断能力，切换配置后元数据可能缓存五分钟。
- 匿名身份使用站点签名的 HttpOnly Cookie，生产环境启用 Secure。清除 Cookie、切换浏览器或更换服务器 HMAC 盐会失去对原身份、投稿进度和申诉入口的访问。众审表保存身份和网络的加盐摘要，不保存明文 IP、Cookie 或额外原稿副本。
- 反向代理必须正确传递客户端地址，后端只应信任实际代理。每篇稿件按浏览器身份和网络来源双重去重，IPv4 按地址、IPv6 按 /64 网段判断。共用出口的访客可能无法审核同一稿，换浏览器同时换网络也可能绕过限制，无法保证一人一票。

## 榜单与审核权限

前端根据 `/api/v1/meta` 中的 `capabilities.leaderboard` 和 `capabilities.audit_logs` 显示新入口。旧后端仍可使用广场、投稿和审核。升级后等待元数据缓存过期（最长 5 分钟）并刷新页面。

- `/leaderboard` 展示日榜，`/leaderboard?period=week` 展示周榜。北京时间每日或周一零点开始，按服务端收票时间统计当前审核轮次的有效赞踩，至少一赞才上榜。剔除封禁实例、未公开和超出所选分级的内容。按 Wilson 分、赞数、发布序号依次降序。页面默认展示前 20 名。
- `GET /api/v1/leaderboard` 支持 `period=day|week`、`max_nsfw=0|1|2` 和 `limit=1..50`。返回的 `entries` 包含本期票数、得分和条目详情，详情中的累计票数可能与本期不同。
- `/admin` 的「审计」可按操作、条目 ID 和权限范围内的操作员筛选。接口 `GET /api/v1/admin/audit-logs` 支持 `action`、`username`、`target_id`、`limit` 和 `offset`。多人同时审单时，前端随审单请求发送 `expected_review_epoch`，服务端在同一事务校验状态和轮次，过期操作返回 409。

| 角色 | 审核及复核 | 手动下架 | 操作记录 |
| --- | --- | --- | --- |
| `moderator` | 可用 | 无 | 本人 |
| `auditor` | 无 | 无 | 团队，只读 |
| `super_admin` | 可用 | 可用 | 团队 |

## 可选短视频

默认关闭，原有白名单外链视频仍可使用。启用前检查存储配额、播放流量和私有存储权限。Docker 镜像包含 FFmpeg，裸机需安装 `ffprobe` 和 `ffmpeg`。后端设置 `CAPABILITY_VIDEO_FILE=true`，核对 `API_BASE_URL` 和 `WEB_BASE_URL` 为浏览器可达的 API 和站点地址。R2 需分开配置私有桶和公开桶，私有桶不能绑定公开域名。自建站将 `hub-web/public/_headers` 中的媒体与连接来源改为自有域名。

1. 通过 `GET /api/v1/meta` 确认 `capabilities.video_file` 已开启。网页或插件可提交一条不超过 8 MiB、15 秒的 H.264 MP4，可含一条 AAC 音轨和文字说明。投稿前自行移除画面和声音中的隐私信息。
2. 调用 `POST /api/v1/submissions/media` 上传文件，再用返回的 `media_id` 提交 `{"type":"video_file","media_id":"…"}`。服务端校验音视频流、时长、尺寸和大小，去除容器元数据并重新封装，不转码。未通过审核只能凭审核权限或有时限的签名预览。
3. 过审后分享 `/m/{id}` 详情页，播放器访问 `/api/v1/v/{id}`。每次请求校验公开状态并支持 HTTP 单范围读取，视频保留在私有存储。带宽由 API 服务承担。
4. 通过下文定时任务执行冷清理。距最近一次审核通过及最后一次公开播放均满 30 天的短片自动下架并写入同步墓碑，播放时间按小时合并记录。手动下架、熔断复核时公开播放立即停止。

## 快速部署

### 1. 前端一键部署到 Cloudflare Pages (`hub-web/`)

在 Cloudflare Dashboard → **Workers & Pages → Create → Pages → Connect to Git** 选择 `anka-afk/sowing-discord-hub`：

| 配置项 | 填写值 |
| :--- | :--- |
| Production branch | `main` |
| Root directory (Path) | `hub-web` |
| Build command | `npm run build` |
| Build output directory | `dist` |
| 环境变量 `NODE_VERSION` | `22` |
| 环境变量 `VITE_API_BASE_URL` | `https://banshi-api.ankaanka.org` |
| 环境变量 `VITE_TURNSTILE_SITE_KEY` | *(可选，接入 Cloudflare Turnstile 后填入)* |

部署完成后在 **Custom domains** 绑定 `banshi.ankaanka.org`。

### 2. 后端一键部署到 1C2G VPS (`hub-backend/`)

```bash
git clone https://github.com/anka-afk/sowing-discord-hub.git
cd sowing-discord-hub/hub-backend
cp .env.example .env
# 编辑 .env：务必替换 JWT_SECRET、HMAC_SALT、COLLECTOR_HMAC_SECRET、ADMIN_PASSWORD，
# 并填入 Cloudflare R2 凭证（或留 STORAGE_BACKEND=local + Cloudflare CDN）与 API_DOMAIN=banshi-api.ankaanka.org

# 一键启动后端 + Caddy 自动 HTTPS + Litestream 实时备份 SQLite 至 R2
docker compose --profile production up -d --build
```

#### 管理多位可信审核员账号（CLI）

```bash
docker compose exec hub-api python -m app.cli_admin list
docker compose exec hub-api python -m app.cli_admin create --username alice --password "StrongPassword!" --role moderator
docker compose exec hub-api python -m app.cli_admin set-active --username alice --active false
docker compose exec hub-api python -m app.cli_admin reset-password --username alice --password "NewPassword!"
```

创建账号时可通过同一条 `create` 命令指定 `--role auditor`，为只读审计员分配独立账号。

#### 定时清理过期/拒审媒体（Cron）

```bash
# 每日凌晨 4 点清理 拒审满 7 天、待审满 21 天的媒体及 30 天未播放的过审短片（保留 sha256/phash 防重投）
0 4 * * * cd /path/to/sowing-discord-hub/hub-backend && docker compose exec -T hub-api python -m app.jobs
```

### 3. 运行单官方号投稿群采集器 (`collector/`)

```bash
cd sowing-discord-hub/collector
cp config.example.yaml config.yaml
# 填写 onebot.ws_url、watch_groups 以及与后端一致的 hub.shared_secret
docker build -t sowing-collector .
docker run -d --name sowing-collector --restart unless-stopped \
  -v $(pwd)/config.yaml:/app/config.yaml:ro \
  -v $(pwd)/data:/app/data \
  sowing-collector
```
