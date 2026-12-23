# sowing-discord-hub Web 前端与极速审核台 (`hub-web`)

基于 **Vue 3 + TypeScript + Vite** 构建的静态 SPA，适配 **Cloudflare Pages** 零成本部署。

## 核心页面与功能

- **首页广场 (`/`) & 单条详情 (`/m/:id`)**
  - 对接 `GET /api/v1/feed`、`GET /api/v1/random`、`GET /api/v1/items/{id}`
  - 支持按 `tags`、`max_nsfw`（L0/L1/L2）筛选与游标翻页
  - 支持 `text`、`image`、`gif`、`chat_record`、`video_link` 与按站点能力开启的 `video_file`
  - 优雅处理 `410 Gone` 紧急下架墓碑状态
- **史王榜 (`/leaderboard`)** 支持日榜、周榜、分级筛选和详情跳转。
- **社区众审 (`/crowd`)**
  - 当 `/api/v1/meta` 返回 `capabilities.crowd_review=true` 时，桌面和手机导航显示众审入口。无需申请或考试，点击领取后才展示一份随机稿件，限时十分钟。可以投通过票、拒绝票、转交风险或跳过。
  - 默认只展示主动同意的文字新稿。全量模式支持各来源、各类型稿件，媒体按有效派单获取，聊天发言人使用临时代号，敏感内容转人工。预览和票据只保留在页面内存中。
  - 个人区展示匿名代号、积分、信誉权重、已结案准确率和贡献榜。累计 10、50、100 分分别获得热心审史员、资深审史员、史库守望者称号。
  - 投稿人可用原浏览器打开 `/crowd#appeals` 查进度，无需领取审稿任务。众审自动拒稿后七天内可申请一次人工复核。清除 Cookie 或换浏览器将无法关联原匿名身份。
- **真人投稿页 (`/submit`)**
  - 支持图片/GIF 拖拽多图上传（`POST /api/v1/submissions/media`），命中 `duplicate: true` 立即友好提示「火星了」并按隐私规则决定展示已有详情链接或待审提示
  - 内置结构化聊天记录编辑器（最多 50 条气泡、支持文字与插图、右侧实时所见即所得预览、本地隐私正则预警）
  - 支持白名单视频外链、纯文本以及按站点配置启用的 MP4 短视频。每次上传和最终提交分别获取 Turnstile 验证票据。
- **管理员极速审核台 (`/admin`)**
  - 待审区提示众审进度、风险和仲裁票数，复核区标记众审申诉。超级管理员可在审计区按投稿 ID 查询匿名投票记录，暂停或恢复投票资格。
  - 审计面板支持个人与团队记录筛选。审核员只读本人记录，审计员可看全站记录，超级管理员可审单与下架。
  - JWT 登录（`POST /api/v1/admin/login`）与运营概览条（`GET /api/v1/admin/stats`）
  - 单卡聚焦 + 后 2 条待审媒体预加载 + 键盘流快捷键：`A` 通过、`R` 拒绝（`1` 重复 / `2` 违规 / `3` 质量低）、`N` 切换 `nsfw_level`、`T` 快选标签、`Space` 跳过
  - 决策辅助告警栏：展示后端 `similar_items`、投稿者过审率、服务端+本地正则隐私告警
  - 浏览器端 Canvas 切片渲染引擎 (`src/utils/chatRenderer.ts`)：固定 `1080px` 宽、按完整气泡边界分页、单张高度 `<= 1920px`、导出 `image/webp` 并在点击 `A` 通过时自动上传至 `POST /api/v1/admin/media` 随审单提交
  - 超级管理员可使用 Kill Switch 紧急下架，支持按条目 ID 或已过审列表一键触发 `POST /api/v1/admin/items/{id}/takedown`

## 本地开发与构建

```bash
cp .env.example .env.local
npm install
npm run dev      # 默认 http://localhost:5173，代理 /api 与 /media 至 http://127.0.0.1:8000
npm test         # 运行 Vitest 单元测试
npm run build    # TypeScript 类型检查 + 生产构建至 dist/
npm run preview  # 本地预览 dist/
```

## Cloudflare Pages 部署说明

众审使用 API 主机签发的 HttpOnly Cookie。前端与 API 应部署在同一站点的 HTTPS 域名下，或通过同源代理访问。请将前端完整来源加入后端允许的来源列表，避免跨站 Cookie 和凭据请求被浏览器拦截。

- **Build command**: `npm run build`
- **Build output directory**: `dist`
- **Root directory**: `hub-web`
- **Environment variables**:
  - `VITE_API_BASE_URL`: 后端 API 域名（如 `https://api.example.org`，同源反代可留空）
  - `VITE_TURNSTILE_SITE_KEY`: Cloudflare Turnstile Site Key（留空则降级放行）
- SPA 路由回退已由 `public/_redirects` (`/* /index.html 200`) 自动配置。
