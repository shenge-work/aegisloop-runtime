# 前端主流程设计：从"演示柜"到"能跑完一条任务"

日期：2026-12-04｜状态：设计稿，未实现｜前置事实：`web/console.html`（提交 `aff41e7` 起）、`src/aegisloop/api/routes/`

## 一、现状诊断（基于代码实地勘察，不是猜测）

现有 `web/console.html` 是 134 KB 单文件、零构建、手写 CSS 的控制台，设计语言已经成型（近黑画布、发丝描边、白色胶囊）。它能做的事和不能做的事很清楚：

**能**
- 创建任务：`POST /v1/tasks`（`createTask` → `apiFetch`）。
- 读任务与事件：`GET /v1/tasks/{id}`、`GET /v1/tasks/{id}/events?after=`。
- 拉计划、用量、测评报告：`/v1/plans`、`/v1/usage`、`/v1/benchmark-runs`。
- 健康探测：`/health/ready`、`/v1/info`。

**不能（也就是"粗糙"的真实含义）**
1. **真假混排**：页面里同时存在硬编码 fixture（`EV(...)`、审计样例、`ARTIFACT`）和真实接口数据。演示效果好看，但看的人分不清哪条是真的。
2. **审批是只读的**：审批页只有静态样例，没有 `POST /v1/approvals/{id}/decision`，四眼审批这条主线在 UI 上走不通。
3. **没有任务列表接口**：后端只有 `GET /v1/tasks/{id}`，没有 `GET /v1/tasks`。刷新一下页面，之前创建的任务就找不回来。
4. **没有身份/租户切换**：`/v1/me`、`/v1/roles` 已存在，但页面写死 `demo-tenant/demo-analyst`，跨租户隔离和多角色看不到。
5. **SSE 没用上**：后端 `GET /v1/tasks/{id}/stream` 已支持 `Last-Event-ID` 和游标（迁移 `0018` 用 `LISTEN/NOTIFY` 唤醒），前端却只轮询/水合。
6. **没有证据出口**：跑完一条任务，拿不到"这个结果可信"的一键导出（trace、审计校验、产物哈希）。

结论：它不是"前端很丑"，是**主流程在审批这一步断掉，且数据来源不可信**。改版目标不是换皮，是把这条链闭合。

## 二、"跑通主流程"的定义

从空库启动，只用浏览器，不改代码、不手敲 curl，完成：

> 选身份 → 建任务 → 看事件流实时推进 → 遇到审批 → 换一个 reviewer 身份批准 → 任务继续到完成 → 打开产物与状态哈希 → 导出证据包。

其中"换身份"必须是真的换（不同租户/角色），因为四眼审批的前提是 reviewer ≠ requester，前端不能自己"假装换人"，服务端要校验。

## 三、信息架构（六屏，一屏一件事）

| 屏 | 路由 | 主要内容 | 关键接口 |
| --- | --- | --- | --- |
| 任务台 | `/` | 我的任务列表、状态胶囊、创建入口 | `GET /v1/tasks`（**需新增**） |
| 新建任务 | `/new` | goal、harness、预算、幂等键 | `POST /v1/tasks` |
| 任务详情 | `/tasks/:id` | 事件时间线（SSE）、attempt、状态哈希、产物 | `GET /v1/tasks/{id}/stream`、`/events`、`/trace` |
| 审批收件箱 | `/approvals` | 待办、四眼提示、批准/拒绝、超时 | `GET /v1/approvals`（**需新增**）、`POST /v1/approvals/{id}/decision` |
| 评测与证据 | `/benchmarks` | 运行列表、每配置均值/成本、原始文件链接 | `GET /v1/benchmark-runs`、`GET /v1/benchmark-runs/{id}` |
| 审计 | `/audit` | 审计条目、哈希链校验结果 | `GET /v1/audit`、`GET /v1/audit/verify` |

两个后端缺口必须补，否则主流程不成立：

```text
GET /v1/tasks?tenant=&status=&limit=20&cursor=      # 按租户过滤，按 created_at 倒序
GET /v1/approvals?status=pending&tenant=&limit=20   # 审批收件箱
```

列表接口要复用现有的租户作用域和 RBAC 判定，不能在前端过滤——前端过滤等于把越权数据发给了浏览器。

## 四、技术选型：继续零构建，但拆成模块

**推荐：原生 ES Modules + 一套 design token，不加框架、不加 Node 工具链。**

理由：
- 部署仍是"一个 Python 进程 + 静态文件"，`make run` 就能演示，个人站也好挂。
- 现有 CI 只有 pytest，引入 Vite/React 会多一条构建链和锁文件，收益对 6 个屏不成立。
- 现有 `console.html` 的视觉资产可以直接抽成 token，改造成本低。

**什么时候升级到 Vite + React + TS**：屏幕数超过 10、需要多人并行改前端、或者要做复杂表格/虚拟滚动时。现在不是。

目录建议：

```text
web/
  console.html          # 保留：?mode=demo 的静态演示柜，明确标注"演示数据"
  app/
    index.html
    styles.css          # 只放 token 与基础组件
    app.js              # 路由 + 顶层 store + 渲染调度
    api.js              # fetch 封装、错误码映射、身份头
    stream.js           # SSE + Last-Event-ID + 指数退避重连
    views/tasks.js  new-task.js  task-detail.js  approvals.js  benchmarks.js  audit.js
    ui.js               # 状态胶囊、时间线行、空态、错误条
```

单文件拆成 8 个文件，每个不超过 200 行；`app.js` 只做 `route → view(state)`，不写业务细节。

## 五、主流程时序（按真实接口写）

1. **身份**
   `GET /v1/me` 拿 `tenant_id`、`role`；顶部下拉切换身份（演示环境提供 2 个租户、3 个角色），切换后所有请求带同一身份，页面显示"当前身份 = 谁"。
2. **建任务**
   表单字段：`goal`、`harness_version`（默认 `h1-basic-v1`）、`budget`、`client_request_id`（前端生成 UUID，重复提交复用同一个键）。`POST /v1/tasks` → 201。429 表示队列饱和，显示"排队中，稍后重试"，不要自动重试。
3. **看事件流**
   打开详情页立刻连 `GET /v1/tasks/{id}/stream`，把返回的 `id:` 记成 `lastEventId`；断线后用 `Last-Event-ID` 重连，重连失败降级为 `GET /events?after=<lastSeq>` 每 2 秒轮询。时间线按 `seq` 排序，重复 `seq` 去重——这本身就是"事件即真相"的现场演示。
4. **审批**
   收到 `APPROVAL_REQUESTED` 时，详情页出现"去审批"按钮；审批收件箱按 `approval_id` 展示请求方、动作、风险级别、超时时间。决策时必须换 reviewer 身份，前端把当前身份显示在按钮旁（"以 reviewer-2 批准"）。批准后回到详情页，继续看事件。
5. **完成**
   终态（`COMPLETED` / `FAILED` / `CANCELED`）后展示：产物 URI、`state_hash`、attempt 数、token/工具调用计数；失败要显示失败码（如 `HARNESS_VERSION_MISMATCH`）。
6. **导出证据包**
   前端拼一个 JSON 下载：`{task, events, trace, audit_verify, benchmark_run_id?}`，文件名带任务 ID 前 8 位。这是给第三方复核的最小单元，也是视频里最亮的一下。

## 六、状态与事件映射

| TaskStatus | 胶囊文案 | 颜色 | 允许动作 |
| --- | --- | --- | --- |
| `PENDING` | 排队中 | 中性 | 取消 |
| `RUNNING` | 执行中 | 绿 | 取消 |
| `WAITING_APPROVAL` | 等待审批 | 黄 | 去审批、取消 |
| `CANCELING` | 取消中 | 黄 | 无 |
| `COMPLETED` | 已完成 | 绿 | 看产物、导出 |
| `FAILED` | 失败 | 红 | 看失败码、重跑（新任务） |
| `CANCELED` | 已取消 | 灰 | 无 |

事件行只翻译人话，不堆 JSON：`MODEL_RESULT_COMMITTED` → "第 2 步：决定调用 write_report"；`TOOL_RESULT_RECORDED` → "工具返回，写入产物"；`LEASE_REAPED` → "租约过期，被 reaper 接管"。原始负载放在展开区。

## 七、错误与边界（这些决定"像不像真系统"）

- **SSE 断线**：先重连 3 次（1s/2s/4s），仍失败降级轮询；顶部显示"实时连接已断开，正在轮询"。
- **404**：跨租户访问一律 404，前端文案写"任务不存在或无权访问"，不暴露存在性。
- **409**：同 `client_request_id` 重复提交，直接跳转到已有任务，不报错。
- **429**：队列饱和，显示当前队列深度（若接口提供），禁用提交 10 秒。
- **审批过期**：列表里标"已超时"，禁止再决策；不要静默刷新掉。
- **身份切换后**：清空当前详情页数据，重新拉取，避免把上一个租户的数据留在屏幕上。
- **空态**：每个屏都要有"还没有任务/没有待审批"的说明和下一步按钮。

## 八、视觉

沿用现有 token，不新造一套：

- 背景 `#070709`，面板 `#0c0c0f`，描边 `rgba(255,255,255,.07)`；强调色只用三个：绿 `#5ddba4`（成功）、黄 `#e5b968`（等待）、红 `#ef8272`（失败）。
- 状态胶囊、时间线、键值表三件套足矣；不引入图表库，测评页用表格 + 进度条。
- 演示数据统一加斜纹底色和"DEMO"角标，真实数据白底；两种数据永不混排在同一列表里。

## 九、验收清单

- [ ] 空库执行 `make db-up && make run`，浏览器完成第二节整条链，全程无 curl。
- [ ] 同一 `client_request_id` 连点两次，只创建一个任务（`attempt_count = 1`）。
- [ ] 关掉 WiFi 再打开，事件不丢、不重、顺序正确（对照 `seq`）。
- [ ] 审批必须换身份才能提交；同身份批准返回 403/409，页面给出明确提示。
- [ ] 跨租户访问任务返回 404，且页面不泄露任务是否存在。
- [ ] 失败任务显示失败码；`HARNESS_VERSION_MISMATCH` 能一眼看到。
- [ ] 导出证据包能被 `python -m json.tool` 解析，字段与本文第五.6 一致。
- [ ] 每个数字（均值、成本、吞吐）旁有"来源"链接，指向 `docs/evidence/raw/`。
- [ ] 演示模式 `?mode=demo` 与真实模式视觉上可区分，不共用列表。
- [ ] 页面在 1280×800 和 1512×982 两档不横向滚动。

## 十、分期

**M0 打通（约 2–3 人日）**
补两个列表接口 → 拆 `web/app/` 骨架 → 任务台/新建/详情（SSE）→ 审批收件箱与决策 → 导出证据包。做完 M0 才能拍前端镜头。

**M1 治理（约 1–2 人日）**
身份切换、租户下拉、审计页哈希链校验、用量与配额。

**M2 证据页（约 1 人日）**
读 `docs/evidence/site-summary.json`（见 `docs/evidence-publishing.md`），做四张卡：测试、测评、故障演示、复跑命令。数据由脚本生成，前端不写死。

**明确不做**
3D/粒子动画、深色浅色双主题、移动端适配（除了演示视频的竖版封面）、自研图表库。

## 十一、风险

- **前端过滤当权限**：列表接口必须服务端按租户过滤；否则跨租户演示会变成数据泄露演示。
- **SSE 被代理缓冲**：部署在 Nginx/Cloudflare 后面要关缓冲（`X-Accel-Buffering: no`），否则"实时"变成批量到达。
- **演示数据回流**：`console.html` 里的 fixture 不要搬进新页面；需要演示就开 `?mode=demo` 的独立数据源，并在页面上写明。
- **审批身份可伪造**：前端只是显示，决策权限必须由服务端按 reviewer 身份与四眼规则判定，前端传什么都不算数。
