# AegisLoop 交付物索引（deliverables/）

本目录是 AegisLoop 面试交付包的入库快照，2026-12-04 从本地交付包纳入版本管理。除 `demo/video/manifest.json` 中的本机绝对路径改写为 `<repo-root>/` 占位外，文档、数据、视频与源码快照均按原件收录，未改写评测数字、哈希与失败 case。

- **代码基线：** `0f75425`（全码 `0f7542573bac3d47e1ed5bf122db3dc2ba9ca79e`，含全部代码、证据与视频管线）。
- **远端 HEAD：** `14f2beb`；`0f75425` 之后的提交均为纯文档 / demo manifest 与装配登记小提交，对评测代码零差异。
- **目录性质：** 本目录只承载交付材料与证据副本，不参与运行时构建；可执行代码在 `src/`、`benchmark/`、`demo/`、`tests/`。

---

## 1. 评测数字口径（单一数字源：`source/numbers.json`）

### 1.1 规模与构成

- **390 组** live benchmark（core-v5）= **首轮 312 组** + **二轮补跑 78 组**（`glm-5.2` / zhipu，第 4 家族）；网格为 5 模型 / 4 家族 × 2 Harness × 13 case × n=3。两轮分表呈现、不混算。
- **340 已评分 / 50 失败**；50 个失败中 **40 个为引用幻觉**（产物 / 文档引用未命中已提交证据）、**10 个为工具不可用**。失败 case 原样保留，未删除、未改判。

### 1.2 三种口径（必须并列，不可只挑一个）

| 口径 | 数值 | 分母与读法 |
| --- | --- | --- |
| 已评分均值 | **0.7863** | 分母为 340 条已评分运行；已评分里也包含部分得分，不等于全部满分 |
| 失败计 0 保守均值 | **0.6855** | 50 条失败按 0 分纳入 390 分母后的保守估计 |
| 可评分率 | **87.18%**（340/390） | **可评分率不是任务成功率**；它只表示有多少条运行进入了评分，不代表任务按预期完成 |

### 1.3 用量与成本

- token 合计 **653,434**：首轮 529,231（输入 482,626 / 输出 46,605）+ 补跑 124,203（输入 111,867 / 输出 12,336）。
- **`cost_usd=null`**：本次走百炼免费额度，响应未上报成本字段；这是「没有成本数据」，**不是成本为 0**，不套自估单价。

### 1.4 边界与不可比项

- 每格 n=3、13 个 case，各配置 95% CI 相互重叠；结论只到分层参考与「Harness 是主效应」，**不做强模型排名**。
- 96 组 FakeModel 校准只证明管线与聚合正确，**不与 live 同表比较**。
- core-v2 的 32 组为 2026-12-03 `4db15c9` 时期历史对照（数据集、模型清单、n 均不同），另存 `02-评测原始数据.core-v2-历史.json`，**不与 v5 同表、不混算**。
- 本目录数字对应基线 `0f75425` 的历史记录；未在今天重跑评测，代码变更后旧分数不能继承。

---

## 2. 文件清单

### 2.1 方案文档（PDF）

| 文件 | 是什么 | 口径 / 边界 |
| --- | --- | --- |
| `00-一页速览.pdf` | 1 页速览：六个题目要求 → 六个设计 → 六条证据 | 1 页；数字与第 1 节一致 |
| `01-系统设计说明.pdf` | 14 页主文档：问题拆解、架构、六个考点、评测、边界 | 第 3 章恢复、第 7 章评测；不宣称 exactly-once |
| `02-评测数据一页纸.pdf` | 1 页评测读数：10 配置均值与 95% CI、失败构成、偏差读法 | 三口径并列；可评分率不是任务成功率 |
| `03-评测数字口径说明.pdf`（同源 `.md`） | 1 页口径说明：三组分数为何不可横比、κ 处置、0.7863 合法用法与数字回溯 | 三口径不可互替、不可相加；对外只引用 v6 κ；历史数不作当前能力指标 |

### 2.2 评测数据

| 文件 | 是什么 | 口径 / 边界 |
| --- | --- | --- |
| `core-v5-评测汇总.csv` | 10 配置（5 模型 / 4 家族 × 2 Harness）聚合宽表，含 scored_n / failed_n / scorable_rate / mean_failed_as_zero，附三行口径汇总 | 成本列为空：免费额度无成本字段 |
| `core-v5-评测明细.csv` | 390 条逐 run 明细：case、模型、resolved 版本、家族、Harness、repeat、状态、分数、token、失败原因 | 失败记录原样保留 |
| `core-v5-评测原始数据.json` | core-v5 合计 390 条裁剪原始载荷，数字可回溯 | 裁剪副本；逐 run 原始载荷另见 `docs/evidence/raw/matrix-live-core-v5.json` |
| `core-v6-评测汇总.csv` | 6 case × 5 模型 × 2 Harness 聚合宽表，按 case / 模型 / Harness / 总计四组给出严格与宽松双口径均值及 token 合计 | 14 行 + 表头；174 条已评分、6 条失败 |
| `core-v6-评测明细.csv` | 180 条逐 run 明细：case、模型、家族、Harness、repeat、状态、严格/宽松分数、format_compliance、token、失败原因 | 失败记录原样保留 |
| `02-评测原始数据.core-v2-历史.json` | core-v2 32 组历史对照 | 仅留档对照，不与 v5 同表混算 |

### 2.3 说明

| 文件 | 是什么 | 口径 / 边界 |
| --- | --- | --- |
| `04-复跑指南.md` | 环境要求、三条复跑命令、预期输出、常见问题 | 复跑在干净环境执行；`make benchmark-agent` 需要 `LLM_API_KEY` |
| `05-边界与未做.md` | 主动划边界：已跑通的、只做到最小实现的、故意不做的、已知风险 | 审批前端、OIDC、租户物理隔离、多节点执行面均未生产化 |
| `07-仓库与证据索引.md` | 仓库目录、六条要求 → 证据映射、数字对照、版本基线 | 文档内路径沿用交付包原名，对应仓库位置见第 4 节 |

### 2.4 演示包（`demo/`）

| 文件 | 是什么 | 口径 / 边界 |
| --- | --- | --- |
| `demo/分镜与旁白.md` | 正片与竖版的分镜、时长段、旁白文案 | 时长段与 `video/manifest.json` 一致 |
| `demo/录制清单.md` | 录制过程、脱敏处理、自查结论 | 实拍屏幕区域已强高斯模糊 + 压暗脱敏；含个人信息的原始片段未进交付包 |
| `demo/verification-2026-12-04.md` | 交付前最后一次功能链路复跑与静态检查记录 | 长稳、单任务 31 分钟、390 组 live 评测本次未重跑，依据见第 1.4 节 |
| `demo/demo-2026-12-04.json` | 五镜头实跑输出：normal / recovery / cross-tenant / duplicate-effect / approval-gate | 2026-12-04，基线 `0f75425`；哈希为 run 内自洽，不跨文件对比 |
| `demo/kill-demo-2026-12-04.json` | 外部 `kill -9`：第 4 条事件后被杀，租约过期后 reaper 续写至第 8 条 | `killed_returncode=-9`，序号无空洞，状态哈希一致 |

#### `demo/video/`

| 文件 | 是什么 | 口径 / 边界 |
| --- | --- | --- |
| `feature-full.mp4` | 横版正片，1920×1080，212.80s，h264 + AAC 44.1kHz 单声道 | 旁白为免费 AI 语音（Edge TTS，`zh-CN-YunyangNeural`，非真人录音）；字幕已烧录 |
| `feature-full-silent.mp4` | 横版无声母版，212.80s，无音轨 | 供后期配音或替换音轨 |
| `vertical-full.mp4` | 竖版，1080×1920，61.20s | `reflowed` 重排（fit-width 缩排、上下留背景），**不是中心裁切**；含同款 AI 旁白与烧录字幕 |
| `feature-full.srt` / `feature-full.ass`、`vertical-full.srt` / `vertical-full.ass` | 对应字幕外挂文件 | 与烧录字幕同源 |
| `narration.md` / `narration-vertical.md` | 横版 / 竖版旁白稿 | — |
| `manifest.json` | 录制清单：run id、时长、版式、音轨、命令与证据路径 | 本机绝对路径已脱敏为 `<repo-root>/` 占位；未生成的视频字段保持空列表，不填占位值 |

> 正片时长包含同 run 回放的静态停留；本次真实执行约 33s，实拍片段约 27s，回放段是同一 run transcript 的静态卡片停留，**不是实时执行时长**。不要用不同 run 的片段剪成一次连续执行；需要对比就并排标注 run id。

### 2.5 源码快照（`snapshots/`）

| 文件 | 是什么 | 口径 / 边界 |
| --- | --- | --- |
| `aegisloop-runtime-0f75425.zip` | 代码基线 `0f75425` 的只读整仓快照，1,039,506 字节，sha256 `8eb0e267…a465b`（全值见 `source/numbers.json`） | 离线可看；整仓打包，未拆包重打包 |
| `aegisloop-runtime-e44a4ba.zip` | core-v2 时期历史快照 | 留档对照，**不再作为交付基线** |
| `工作区改动-2026-12-04.patch` | 历史工作区文档改动补丁 | 配合旧快照留档 |

### 2.6 数字来源与渲染源稿（`source/`）

| 文件 | 是什么 | 口径 / 边界 |
| --- | --- | --- |
| `numbers.json` | 单一机器可读数字源：批次、三口径、10 配置、bootstrap 参数、版本与快照哈希 | 本目录所有表的数字以它为准 |
| `numbers-caliber.json` | `03-评测数字口径说明` 的单一数字出处；κ 等待复核值只在此处改一处，重出 PDF | 正文与 HTML 不硬编码 κ 数值 |
| `00-summary.html` / `01-design.html` / `02-benchmark.html` / `03-caliber.html` / `doc.css` | 各 PDF 的 HTML 渲染源稿与样式 | PDF 由 Chrome headless 打印；改数字前先确认证据文件 |

---

## 3. 未入库项及原因

| 未入库项 | 原因 |
| --- | --- |
| 所有 `.DS_Store` | 系统垃圾文件，按 `.gitignore` 忽略 |
| 旧版 `feature.mp4` / `feature.srt` / `vertical.mp4` / `vertical.srt`（15:41 批次） | 已被 `feature-full` / `vertical-full` 系列取代，避免新旧版本混淆 |
| `five-shots.json` / `external-kill.json` / `transcript.log`（video 目录内） | 录屏中间件；仓库 `docs/evidence/raw/` 已有对应 `demo-five-shots.json`、`demo-external-kill.json` |
| `pytest-2026-12-04.xml` | 与已入库的 `docs/evidence/raw/pytest-core-v5.xml` 字节一致，不重复收录 |
| `qa-png/` 目检截图、`qa-manifest.json` | PDF 目检中间产物，体积 3.5MB，不进公开仓库 |
| `gen_numbers.py` 生成脚本 | 内含本机绝对路径，属一次性本地生成工具；数字源以 `numbers.json` 为准 |
| `docs/evidence/raw/pytest-544.xml` | 旧的 544 用例运行记录（含本机路径），已被 592 用例的 `pytest-core-v5.xml` 取代，不入库 |

## 4. 路径对照（交付包原名 → 仓库位置）

| 交付包原名 | 仓库位置 |
| --- | --- |
| `00-一页速览.pdf` … `10-core-v5-评测待更新清单.md`（根目录） | `deliverables/` 根目录 |
| `03-演示包/` | `deliverables/demo/` |
| `03-演示包/video/` | `deliverables/demo/video/` |
| `08-源码快照/` | `deliverables/snapshots/` |
| `_source/`（html / css / numbers.json） | `deliverables/source/` |
| 评测逐 run 原始载荷与统计报告 | `docs/evidence/raw/matrix-live-core-v5*.json`、`stats-live-core-v5-all.json` 等 |

## 5. 公开化检查与风险提示

- 入库前已按 `scripts/scan_public.py` 的规则扫描全部待入库文本：无本机绝对路径、手机号、邮箱、密钥形态（`sk-` / `ghp_` / `AKIA` / `LTAI`）、内网 IP 与内网域名；二进制（PDF / mp4 / zip）只做文件名、大小、编码与字符串抽查。
- 快照 zip 为整仓打包、未拆包重打包；清单级检查未见 `.env`、`.venv`、`.idea`、`.pem` / `.key` 或密钥文件，仅含 `.env.example`。zip 内出现的 `sk-abcdefgh12345678` 是脱敏测试夹具（仓库测试用例的固定假值），**不是真实密钥**。公开分发前建议再次解压复核。
- 视频实拍区域已脱敏；含个人信息的原始片段只留在本机 run 目录，未同步进交付包。

## 6. 诚信边界（沿用交付包口径）

- 不宣称 exactly-once；只承诺 at-least-once + 幂等 + 对账。
- 不把 CI 相互重叠的配置做强模型排名；每格 n=3，结论只到分层参考与「Harness 是主效应」。
- 不把未完成的审批 UI 演成已完成；前端审批接通前只用脚本演示决策。
- 不把 96 组假模型校准混进 live 平均分。
- 不把 core-v2 历史口径与 core-v5 同表混算。
