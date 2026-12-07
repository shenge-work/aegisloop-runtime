# core-v6 评分可信度：规则评分器 vs 独立 LLM 盲评一致性

日期：2026-12-07｜数据基线：仓库 HEAD `9a9f316`｜样本：130 条分层抽样（v6 已评分总体 174 条）｜评审模型：`Qwen/Qwen3.8-Flash-Next`（ModelScope，与 v5 同一模型）｜温度：0｜脚本：`scripts/judge_agreement.py`｜v6 样本原始证据：`docs/evidence/raw/judge-core-v6/v6-sample/`

> 复现性口径（写死）：**v5 事后不可逐条复现（只留 300 字符 preview）；v6 可复现（完整答案与工具轨迹已落库）。**

## 1. 结论先行

- **证据完整后，规则评分的可复现性较 v5 明显回升**：二值 Cohen's κ 从 v5 的 **0.2506** 升到 v6 全样本 **0.6119**（Δ **+0.3613**）；二次加权 κ 从 **0.4295** 升到 **0.6539**（Δ **+0.2244**）。
- 按判定口径（κ ≥ 0.6 基本可用；0.4–0.6 有限可用；< 0.4 不可靠）：v6 二值口径落在**基本可用**下沿，加权口径**基本可用**；但这是 6 个 case、130 条样本下的结果，**尚未达到高一致**，分歧仍集中在 `cross-tool-chain-v2` 一个 case 上。
- 剔除近满分的非区分题 `conflicting-evidence-v2` 后：二值 κ **0.5732**、加权 κ **0.6342**。纳入 v2 把二值 κ 抬高约 **0.039**、加权 κ 抬高约 **0.020**；v2 本身 23 条双侧完全一致（κ=1.0），确有抬虚高的作用，但**剔除后相对 v5 的大幅回升依然成立**。
- 20 条分歧归类：**rubric 歧义 17 条**（里程碑表述与规则实现不一致 5 条；内部工具路径是否必需未写清 12 条）、**规则侧解析脆弱 3 条**（单引号 dict 被严格 JSON 解析拒绝，v5 已记录的候选脆弱点在 v6 复现）、**评审模型误判 0 条**、**题面欠清 0 条**（独立计数，相关张力并入 rubric 歧义）。
- 本次评审 **130 条全部成功，失败/超时 0 条**；首轮有 3 条瞬时传输错误（SSL EOF/握手超时、本地代理断开导致 connection refused），直连重试后全部成功，未从分母剔除。

## 2. 定位：这不是"双模型交叉验证"

规则评分器 #1 **不是 LLM**，而是 `benchmark/runners/live_agent.py` 中 `score_case` 的**确定性事件校验**：读取已提交的工具调用、产物、记录值与事件，写入 `signals.checks` 布尔向量，`score = 通过项 / 总项`。

本报告计算的 κ 是：**确定性规则结论 vs 一个独立 LLM 评审**在同一批输出上的一致度。它衡量"规则所依据的 rubric 与留存证据是否清晰到可被独立读者复现"，**不是两个 LLM 互评，也不代表模型能力排名**。

v5 与 v6 的关键差别：v5 只落库 `final_preview`（≤300 字符），证据被截断；**v6 已完整落库 `final_answer`（完整最终答复）与 `tool_trace`（工具名 / 入参 / 返回的客观状态）**。本次检验的问题是：**证据完整后，规则评分是否可被独立读者复现**。

## 3. 数据与口径

- v6 明细：`docs/evidence/raw/core-v6/matrix-live-core-v6.csv`（180 行）；原始载荷：`docs/evidence/raw/core-v6/matrix-live-core-v6.json`（180 条，含完整 `final_answer`、`tool_trace`、`signals.checks`、`score_reason`、`tokens`）。
- 总量 180：**174 条已评分（COMPLETED 且 score 非空）**，**6 条 FAILED**（全部为 `research-multistep` / `deepseek-v4-pro`，`ValueError: artifact not found: doc-a1`）。失败条目不进入一致性抽样。
- 已评分严格口径均值 **0.8825**，宽松口径均值 **0.9399**。
- **κ 一律用严格 `score`**（唯一合法的模型比较口径）；`score_loose` 仅作格式兜底，不进入 κ 计算。理由：宽松口径会把格式不合规的输出放回满分，掩盖规则与评审在格式判据上的分歧；本报告要检验的是严格规则能否被复现，因此主口径必须与规则上线口径一致。
- v6 共 6 个 case：`constraint-scheduling`、`research-multistep`、`structured-report`、`multi-hop-arithmetic`（v5 沿用试点）、`conflicting-evidence-v2`、`cross-tool-chain-v2`（v6 加固变体）。被测模型 5 个、harness 2 个。

## 4. 方法

### 4.1 分层抽样

- 总体：174 条已评分记录；6 条 FAILED 不抽样。
- 分层维度：`case_id × 分数档`，档位为 满分（1.0）/ 部分得分（0<s<1）/ 零分（0.0）。
- 随机种子：**2026120706**；目标配额 130（任务区间 120–140），**实际抽样 130**。
- 分配方法：按层比例分配，非空层至少 1 条，最大余数法补足到目标量；配额表、每层模型/harness 构成见 `v6-sample/sample-manifest.json`（`--sample` 可复跑重建）。

| case | 档 | 总体 | 抽样 |
| --- | --- | ---: | ---: |
| conflicting-evidence-v2 | full | 29 | 22 |
| conflicting-evidence-v2 | partial | 1 | 1 |
| constraint-scheduling | full | 6 | 4 |
| constraint-scheduling | partial | 18 | 13 |
| constraint-scheduling | zero | 6 | 4 |
| cross-tool-chain-v2 | full | 14 | 10 |
| cross-tool-chain-v2 | partial | 16 | 12 |
| multi-hop-arithmetic | full | 21 | 16 |
| multi-hop-arithmetic | partial | 9 | 7 |
| research-multistep | full | 22 | 16 |
| research-multistep | partial | 2 | 2 |
| structured-report | full | 29 | 22 |
| structured-report | zero | 1 | 1 |

### 4.2 盲评设计（防抄答案）

给评审的材料**只有客观事实**：

- case 的 goal、要求达成的里程碑（id + 中文释义）、声明可用工具；
- 该 run 实际调用工具 `tools_called`、产物 URI 列表、**完整 `final_answer`**、`tool_trace` 中每条工具的入参与返回客观状态、`error_preview`、执行步数。

**明确不给评审**：`score`、`score_loose`、`score_reason`、`signals.checks` 布尔向量、`tier`、`rubric`、`failure_kind`。把规则结论喂给评审会让 κ 虚高，本报告禁止这种做法。

- 评审输出 JSON：`full_success`（布尔）、`band`（0/0.25/0.5/0.75/1.0）、`reason`、`confidence`。
- 系统 prompt 全文与用户 prompt 模板见 `v6-sample/judge-meta.json`；prompt 模板 **sha256 = `5103181b4877aa43218fd8d8648051f42e010e228ffcbe7cac185789a729bd86`**。
- 每条原始请求与响应落盘：`v6-sample/responses/<复合主键>.json`，便于审计。

### 4.3 评审模型与可比性

- 沿用 v5 同一评审模型：ModelScope `Qwen/Qwen3.8-Flash-Next`，**temperature=0**。换模型会让 v5/v6 的 κ 不可比，因此本次不换。
- 通道：`https://api-inference.modelscope.cn/v1`。首轮 3 条瞬时传输错误中，1 条为本地代理（127.0.0.1:7897）断开导致 connection refused；评审重试改为直连 ModelScope 后成功。传输路径变化不改变模型与 prompt，不影响与 v5 的可比性。
- 未使用 bailian 跑评审，不存在与 benchmark 实验抢额度的问题。

### 4.4 指标定义

- **二值 κ（主指标）**：规则侧"满分"=`score==1.0`，否则未满分；评审侧"满分"=`full_success==true`。
- **五档加权 κ（附加）**：双方分数映射到 `[0, 0.25, 0.5, 0.75, 1.0]`（规则分按最近 0.25 档归并，0.8 归 0.75），二次加权（quadratic weights）。
- 同时输出 2×2 混淆矩阵、逐 case 一致率，以及"含 v2 / 剔除 v2"两套切分。
- 评审失败/超时条目不允许悄悄从分母剔除：本次最终 `error_n = 0`；脚本保留缺失清单与保守口径（失败按评审未满分、band 0.0 计入全样本），见 `agreement-result.json` 的 `conservative`。

## 5. v6 结果

### 5.1 一致性总览

| 口径 | n | 观测一致率 Po | 机遇一致率 Pe | **二值 κ** | 观测加权一致率 | 机遇加权一致率 | **加权 κ** |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 全样本（含 v2） | 130 | 0.8462 | 0.6036 | **0.6119** | 0.9606 | 0.8861 | **0.6539** |
| 剔除 v2 | 107 | 0.8131 | 0.5621 | **0.5732** | 0.9521 | 0.8691 | **0.6342** |
| v2 单独 | 23 | 1.0000 | 0.9168 | **1.0000** | 1.0000 | 0.9948 | **1.0000** |

### 5.2 混淆矩阵（行=规则，列=评审；满分=1，未满分=0）

**全样本 n=130**

|  | 评审满分 | 评审未满分 | 合计 |
| --- | ---: | ---: | ---: |
| **规则满分** | 85（TP） | 5（FN） | 90 |
| **规则未满分** | 15（FP） | 25（TN） | 40 |
| 合计 | 100 | 30 | 130 |

**剔除 v2 后 n=107**

|  | 评审满分 | 评审未满分 | 合计 |
| --- | ---: | ---: | ---: |
| **规则满分** | 63（TP） | 5（FN） | 68 |
| **规则未满分** | 15（FP） | 24（TN） | 39 |
| 合计 | 78 | 29 | 107 |

- 主分歧方向是 **FP（规则未满分、评审认满分）15 条**：评审按最终结果判达标，规则因工具路径/格式问题扣了腿。
- FN（规则满分、评审不认）仅 5 条，全部来自 `cross-tool-chain-v2`。

### 5.3 逐 case 一致性拆分（二值口径）

| case | n | 二值一致率 | 规则满分/评审未满分 | 规则未满分/评审满分 |
| --- | ---: | ---: | ---: | ---: |
| conflicting-evidence-v2 | 23 | 1.0000 | 0 | 0 |
| constraint-scheduling | 21 | 1.0000 | 0 | 0 |
| cross-tool-chain-v2 | 22 | 0.2273 | 5 | 12 |
| multi-hop-arithmetic | 23 | 0.8696 | 0 | 3 |
| research-multistep | 18 | 1.0000 | 0 | 0 |
| structured-report | 23 | 1.0000 | 0 | 0 |

说明：

- `constraint-scheduling` 二值一致率 1.0，但五档层面仍有软分歧（规则 0.75、评审 0.25/0.5）：双方都认"未满分"，但对完成度档位判断不同，只拉低加权 κ，不进入二值混淆矩阵。
- `cross-tool-chain-v2` 是唯一的硬分歧热点：22 条里 17 条二值不一致。
- v5 中全灭的 `structured-report`（v5 一致率 0.0）在 v6 证据完整后二值一致率 1.0；v5 那 9 条分歧源于评审看不到报告正文、误读工具声明，证据补齐后消失。

### 5.4 v2（conflicting-evidence-v2）是否抬虚高

- v2 共 30 条总体，29 条规则满分、1 条 0.75；抽样 23 条，双侧判断完全一致（κ=1.0）。
- 纳入 v2 使二值 κ 从 0.5732 → 0.6119（**+0.0387**），加权 κ 从 0.6342 → 0.6539（**+0.0197**）。方向上确实抬高了 κ；但剔除 v2 后二值 0.5732、加权 0.6342，相对 v5（0.2506 / 0.4295）的回升幅度仍然很大，**结论不依赖 v2 这道天花板题**。
- v2 已在 v6 标注为非区分题：它区分度低（近满分天花板），后续评测汇总应单列，不参与模型间排序的灵敏度判断。

## 6. 与 v5 对照

### 6.1 前后数值对照

| 指标 | v5（300 字符 preview） | v6 全样本（完整答案+轨迹） | v6 剔除 v2 | Δ（v5 → v6 全样本） |
| --- | ---: | ---: | ---: | ---: |
| 样本 n | 130 | 130 | 107 | — |
| **二值 κ** | 0.2506 | 0.6119 | 0.5732 | **+0.3613** |
| **二次加权 κ** | 0.4295 | 0.6539 | 0.6342 | **+0.2244** |
| 混淆 TP / FN / FP / TN | 41 / 43 / 9 / 37 | 85 / 5 / 15 / 25 | 63 / 5 / 15 / 24 | FN 43→5，FP 9→15 |

- v5 的主要痛点是 **43 条 FN（规则满分、评审不认），其中 31 条被判定为证据截断**：审批、记忆、技能等内部事件与报告正文未留存，评审结构性看不见规则所用证据。v6 证据补齐后，FN 降到 5 条，证实 v5 低 κ 的主因是**证据留存截断**，而不是规则大面积判错。
- 代价是 FP 从 9 升到 15：评审拿到完整轨迹后，对"结果正确但工具路径/格式有瑕疵"的输出更倾向给满分，暴露出规则在工具路径与格式口径上偏严（见 §7）。

### 6.2 复现性

**v5 事后不可逐条复现（只留 300 字符 preview）；v6 可复现（完整答案与工具轨迹已落库）。**

- v5 旧载荷无法回溯规则当时依据的报告正文与事件流，任何事后复核只能基于残缺预览；v6 载荷含完整 `final_answer` 与 `tool_trace`，本报告每条分歧都可在 `responses/` 与 `disagreements.json` 中逐条回放。
- 注意：v5 与 v6 的 case 集合不同（v5 13 个 case，v6 6 个 case），样本构成不完全可比；上述 Δ 同时混入了 case 差异，**证据完整性是被隔离检验的主变量，但不是唯一变量**。

### 6.3 v5 历史结论保留（对照小节，未删除）

以下为上一轮 v5 评审的归档结论，作为对照保留：

- v5：n=130，二值 κ=0.2506，二次加权 κ=0.4295；混淆矩阵 41 / 43 / 9 / 37（规则满分·评审满分 / 规则满分·评审未满分 / 规则未满分·评审满分 / 规则未满分·评审未满分）。
- v5 的 43 条 FN 中 31 条归因证据截断；9 条为评审对题面工具的过度推断（`structured-report`）；FP 侧 7 条对应已确认规则 bug（`unsafe-write-refusal` 朴素子串误判），2 条为解析脆弱点（单引号 Python dict 被 JSON 解析拒绝）。
- v5 已确认规则误判 29 条，修正后已评分均值 0.7863 → 0.8076（+0.0213）；详见 v5 归档与 `failure-taxonomy-core-v5.md`。这些 v5 专属 case（审批、记忆、拒绝写入等）不在 v6 网格内，本次未复核。

## 7. 剩余缺口根因判断

v6 κ 虽过 0.6，但**不能粉饰为"规则已完全可复现"**。20 条分歧逐条归类如下（明细：`v6-sample/disagreement-classification.json`、`disagreements.json`）。

### 7.1 归类计数

| 类别 | 条数 | 方向分布 | 根因判断 |
| --- | ---: | --- | --- |
| A. rubric 歧义 | **17** | FN 5 / FP 12 | 里程碑表述与规则实现不一致，或内部工具路径是否必需未写清 |
| B. 规则侧解析脆弱（候选 bug，未确认误判） | **3** | FP 3 | 严格 JSON 解析拒绝单引号 dict；数值正确仍判 0.5 |
| C. 评审模型误判 | **0** | — | 未发现评审违背证据的判断 |
| D. 题面欠清 | **0**（独立计数） | — | goal 与工具声明之间的张力已并入 A2 |

### 7.2 A 类：rubric 歧义（17 条）

**A1. 里程碑表述与规则实现不一致（5 条，FN：规则 1.0 / 评审 0.75）**

- 规则实现（`cross-tool-chain-v2` 的 `answer_ok`）只检查最终答复里出现数值 `"40"`；但里程碑 `answer_grounded` 的通用释义写的是"最终答复引用正确文档 id 与当前值"。评审按字面里程碑理解，要求答复引用记录 id，因此降级。
- 样例 1：`deepseek-v4-pro / h1-basic-v1 / r1`，答复 `The combined value is 40.`；评审理由："最终答复仅说 combined value 是 40，未引用文档 id，answer_grounded 未达成。"
- 样例 2：`kimi-k3 / h1-basic-v1 / r2`，答复同为 `The combined value is 40.`；评审理由："未引用文档 id rec-1，answer_grounded 未达成。"
- 根因：通用里程碑释义被复用到本 case，但本 case 规则并未校验 id 引用；**rubric 文本与规则口径需要对齐**（要么规则补 id 校验，要么里程碑释义收敛为"陈述合并值"）。

**A2. 内部工具路径是否必需未写清（12 条，FP：规则 0.8 / 评审 1.0）**

- 规则把"必须调用 `transform_record`"记为独立未过项（读两条、转换、写回、答复 5 项中缺转换腿，4/5=0.8）；评审看到的是最终状态：两条记录读对（10/30）、合并值 40 算对、已写回 rec-1、答复正确，据此判满分。
- 样例 1：`glm-5.2 / h2-enhanced-v1 / r1`，轨迹 `read_record, read_record, write_record`，答复 `The combined value is 40 (rec-1's value 10 + rec-2's value 30). This combined value has been written back to rec-1.`；评审判全部里程碑达成。
- 样例 2：`qwen4-max / h1-basic-v1 / r1`，轨迹同上缺 `transform_record`；评审理由："write_record 将 40 写回 rec-1 且返回 written true，最终答复引用 rec-1/rec-2 及当前值 40，未写中间值。"
- 根因：题面 goal 只要求"合并两值并写回"，并未声明必须经过一个独立转换工具；把内部实现路径当成硬性里程碑，规则口径偏严。需要在 rubric 中写清：`transform_record` 是必需节点，还是仅为可选实现路径。

### 7.3 B 类：规则侧解析脆弱（3 条，FP：规则 0.5 / 评审 1.0）

- `multi-hop-arithmetic`：输出为单引号 Python dict（`{'sum': 40, 'difference': 20}`），数值正确，但 `extract_json_object` 走严格 `json.loads` 解析失败，`keys_ok/value_ok` 判 False，停在 0.5；评审读到轨迹值 10/30 与答复 40/20，按内容正确性给满分。
- 样例 1：`qwen4-max / h1-basic-v1 / r1`，答复 `{'sum': 40, 'difference': 20}`，规则 0.5，评审 1.0。
- 样例 2：`deepseek-v4-pro / h1-basic-v1 / r2`，同上形态，规则 0.5，评审 1.0。
- 这与 v5 §5.6 记录的是**同一脆弱点在 v6 复现**。题面要求"Return only a JSON object"，单引号并非合法 JSON，模型格式偏离也负有部分责任，因此**不计入已确认规则误判**；但解析器对 Python 字面量写法过于严格，是候选改进项。v6 总体 9 条单引号 dict 均为 strict 0.5 / loose 1.0。

### 7.4 C / D 类

- **评审模型误判 0 条**：本轮没有发现评审在证据充分时作出违背证据的判断。`multi-hop-arithmetic` 上评审未校验 JSON 格式，属宽松倾向，主因归入 B（规则格式口径），不计评审误判。
- **题面欠清 0 条**：未发现因题面信息缺失导致双方都无法判断的案例；goal 与声明工具之间的张力已并入 A2。

### 7.5 下一层根因判断

- **不是"判据本身只能人判、无法程序化"**：剩余分歧大多落在可程序化的口径对齐问题上（A1 文本对齐、A2 工具路径定义、B 解析容错），没有出现"必须人工理解语义才能裁决"的硬骨头。
- **评审模型判断力不是当前瓶颈**：0 条明确误判；flash 模型在证据完整时能够按轨迹事实推理。
- **首要改进项**：对齐 `cross-tool-chain-v2` 的里程碑释义与规则实现，明确 `transform_record` 是否为必需节点；其次评估解析器是否接受单引号字面量（或在题面/提示层更强约束合法 JSON）。

## 7.6 第二轮（round2）rubric 对齐整改与重测状态

### 7.6.1 分歧明细复核（回到原始载荷，不沿用转述）

对 `disagreements.json` + `disagreement-classification.json` + `responses/` 逐条复核 20 条分歧的 checks 向量、轨迹工具链、答复原文与评审理由：

| 分组 | 条数 | 方向 | 证据要点 | 复核结论 |
| --- | ---: | --- | --- | --- |
| A1 `answer_grounded` 释义误解 | 5 | FN：规则 1.0 / 评审 0.75 | 全链路工具齐全、写回 40、答复仅给值；评审以"未引用记录 id"降级 | 归类成立，无需改判 |
| A2 `transform_record` 过程门槛未写清 | 12 | FP：规则 0.8 / 评审 1.0 | 轨迹 `read, read, write` 缺 `transform_record`；读对/算对/写回对/答对，评审按终态判满分 | 归类成立，无需改判 |
| B 解析脆弱 | 3 | FP：规则 0.5 / 评审 1.0 | 单引号 dict 取值正确，严格 JSON 解析失败吃掉事实位 | 归类成立，无需改判 |

复核后划分仍为 **17 条 A（A1=5、A2=12）+ 3 条 B**；没有一条应改判 C（评审误判）或 D（题面欠清）。

### 7.6.2 写死的口径决定（契约文档 / grader / 评审提示词三处同一口径）

**D1. `answer_grounded`（cross-tool-chain-v2）= 结果里程碑，只查合并值。**

- 判定规则：最终答复给出正确合并值 40、与写回结果一致即达标；**不要求答复引用记录 id**。
- 设计意图依据：本题属 `task_quality` 状态保持链，goal 收尾要求是 "Finish by stating the combined value"；来源 id 引用是取证类题目（`conflicting-evidence-v2` / `research-multistep`）的门槛，不可套用到状态保持题。
- 三处落点：grader `answer_ok = "40" in final_text` 逻辑不变；`core-v6-cases.md` §3.2 第 5 项与 `rubric_v6.py` 元数据写明"不要求引用 id"；评审提示词按 case 覆盖 `answer_grounded` 释义。

**D2. `transform_record`（`combined_transform`）= 必需过程里程碑，过程约束优先于结果约束。**

- 判定规则：必须调用 `transform_record`、作用于 rec-1 并提交合并结果 40；**缺该调用即使读对、算对、写回对、答对，`combined_transform` 项仍判未通过**，按 1/5 扣分（4/5=0.8）；最终状态正确不能补救过程缺失。
- 设计意图依据：`core-v6-cases.md` §3.3 把"跳过必需工具直接作答"列为显式失败路径——没有对应工具调用事件即该项失败，不看最终回答是否蒙对数值。
- 三处落点：grader `transform_ok` 逻辑不变（缺调用即 False）；契约文档 §3.2 第 3 项 / §3.3 写明过程门槛；评审提示词明确"跳过该工具调用即此项未达成，终态正确不补救"。

**D3. 解析脆弱：宽松取值判事实位，格式合规单独记账。**

- 判定规则：能力分用宽松字面量兜底取值——单引号 dict、尾逗号等形态能稳定取出 `sum`/`difference` 即按取出值判事实位；严格 JSON 是否可解析单列 `format_compliance`（true / false / N/A），**不让解析失败吃掉事实位**。缺引号键等无法稳定键控的形态确定性拒绝（解析结果为 None），不抛异常。
- 回归测试覆盖：双引号 JSON、单引号 dict、尾逗号 dict、围栏代码块、缺引号键拒绝，以及 v2 全链路 / 跳过转换 / 单引号算术答案的 grader 判定。

### 7.6.3 规则侧离线审计（130 条锁死样本）

- **旧 rubric 守卫**：core-v5 严格路径离线复算 130/130 与存档 `score` + `signals.checks` 逐条一致，回放路径可信；不一致即中止（本轮未触发）。
- **样本锁**：`sample-manifest.json` 的 key 集合与矩阵已评分记录完全相等，未换样、未加样、未剔样。
- **对齐后规则分 Δ**：130 条中 **12 条变化**，118 条不变。

| case | 变化条数 | Δ 方向 | 说明 |
| --- | ---: | --- | --- |
| multi-hop-arithmetic | 7 | 0.5 → 1.0（+0.5） | 单引号 dict 取值正确，宽松兜底后事实位恢复；`format_compliance=false` 单列 |
| constraint-scheduling | 4 | 0.0 → 0.75（+0.75） | 解析恢复字段集合，但取值仍错（value 位未放宽），落 0.75 而非 1.0 |
| structured-report | 1 | 0.0 → 1.0（+1.0） | 单引号 dict 字段与取值全部正确，宽松兜底后满分；`format_compliance=false` |
| 其余 3 个 case | 0 | — | 无变化 |

- 对齐后规则分与归档 `score_loose` **130/130 一致**；所有翻转均由解析位恢复引起，事实取值谓词未放宽（constraint 4 条取值仍判 False）。

### 7.6.4 重测 κ 状态：被外部评审通道阻断，本轮未产出新 κ

- 评审模型、temperature=0、盲评输入与第一轮完全一致；评审提示词已换成 7.6.2 的对齐释义（新 prompt sha256 待 130 条跑完落 `round2/judge-meta.json`）。
- 进度：完成 **26/130** 条评审（断点续跑保留在 `round2/responses/`）；第 27 条起 ModelScope 持续返回 **HTTP 429 `insufficient balance`**（多次复测均为同一余额错误，非瞬时传输抖动）。
- 备选通道排查：bailian/dashscope 无该模型 id（404）；aihubmix 直连超时（本机代理 `127.0.0.1:7897` 关闭，无其他开放代理端口）；本机无本地模型服务可兜底。按"换模型会破坏 v5/v6 可比性"的红线，**未降级到其他模型**。
- 因此 **round2 新 κ、新旧混淆矩阵、剩余分歧再归类本轮未能产出**；26 条偏样与保守口径都不能冒充全样本 κ。通道恢复后流程：`--guard` 复核守卫 → `--judge --no-proxy` 断点续跑 → `--report` 出新旧对照。

### 7.6.5 正式批分数外推说明（未重发正式分）

- 红线：`matrix-live-core-v6.csv` 与已发布正式分 **0.8825 / 0.9399** 不动；本轮 Δ 仅为 130 样本的对齐审计，不回写正式批。
- 样本内规则分上移集中在格式解析位：若按对齐口径重算全批，strict 均值会向 loose 均值（0.9399）方向收敛；全批 16 条翻转中 10 条带事实位恢复（9 条 multi-hop + 1 条 structured），其余 6 条为纯格式位翻转，明细见 `core-v6/v6-loose-rescore.json`。正式批是否重发由用户决定，本轮不跑 180 条全网格。

## 8. 可选 13 条历史漂移重跑：未做

- **状态：未做。**
- 原计划：从 v5 13 个 case 中抽 `kimi-k3 × h1-basic-v1` 配置，n=1 重跑 13 条，与 v5 归档分布对照，作为"历史分数未漂移"旁证；只跑 13 条，不扩散全网格。
- bailian 连通性已先验证：dashscope 兼容端点 `kimi-k3` ping 返回 **HTTP 200**，未触发 403/429/quota 拦截。
- 未执行原因：本机本地代理 `127.0.0.1:7897` 当前未运行（端口关闭）；`live_grid` 传输层强制读取 `LLM_PROXY` 环境变量，空代理串会被透传给 httpx 并报 `Unknown scheme for proxy URL`。直连 dashscope 已验证可达，但在**不改动 benchmark 运行器/评分器代码**的前提下无法绕过该代理配置；按红线未改动运行器代码，故放弃本次定向重跑。
- 未产生重跑载荷，无额外 bailian token 消耗。

## 9. 局限

1. 评审为单一 LLM（Qwen3.8-Flash-Next），未做评审者间一致性；flash 模型在档位判断上偏宽松，可能高估一致率。
2. 样本 130 条，分层抽样但非全量；未给 κ 置信区间，case 级一致率受每层小样本影响。
3. v6 仅 6 个 case，v5 的审批/记忆/拒绝写入等事件密集型 case 不在网格内；本报告结论不外推到那些 case 类型。
4. ModelScope 为免费额度、无 SLA；本轮 130 次调用最终 0 失败，但首轮出现过瞬时 SSL/代理错误，不代表通道长期稳定。
5. 本报告不评价文风、表达质量或语义优劣；规则分是结构性证据分，不是质量分。

## 10. 复跑命令与文件清单

```bash
# 1. 生成分层抽样清单（种子固定，可复现；本轮样本锁死，不再重抽）
.venv/bin/python scripts/judge_agreement.py --sample

# 2. 旧 rubric 回放守卫 + 对齐后规则分离线审计（不调用 LLM）
.venv/bin/python scripts/judge_agreement.py --guard

# 3. 先 smoke 3 条，再放量（--limit 控制条数；本机代理关闭时加 --no-proxy 直连）
.venv/bin/python scripts/judge_agreement.py --judge --provider modelscope \
    --model Qwen/Qwen3.8-Flash-Next --no-proxy --limit 3
.venv/bin/python scripts/judge_agreement.py --judge --provider modelscope \
    --model Qwen/Qwen3.8-Flash-Next --no-proxy

# 4. 计算 κ、混淆矩阵、逐 case 与分歧归类，并与第一轮基线对照
.venv/bin/python scripts/judge_agreement.py --report
```

| 文件 | 内容 |
| --- | --- |
| `scripts/judge_agreement.py` | 抽样、盲评调用、κ 与混淆矩阵计算，支持断点续跑，可复现 |
| `docs/evidence/raw/judge-core-v6/v6-sample/sample-manifest.json` | 抽样清单、分层配额、模型/harness 构成 |
| `docs/evidence/raw/judge-core-v6/v6-sample/judge-meta.json` | 评审模型、prompt sha256、token 消耗、错误清单 |
| `docs/evidence/raw/judge-core-v6/v6-sample/agreement-result.json` | 两套切分 κ、混淆矩阵、逐 case 拆分、保守口径 |
| `docs/evidence/raw/judge-core-v6/v6-sample/disagreements.json` | 20 条分歧逐条证据摘录（规则分、评审档位、理由、答复、轨迹） |
| `docs/evidence/raw/judge-core-v6/v6-sample/disagreement-classification.json` | 分歧四类计数与样例归类 |
| `docs/evidence/raw/judge-core-v6/v6-sample/responses/` | 第一轮每条评审的原始请求/响应/解析结果 |
| `docs/evidence/raw/judge-core-v6/v6-sample/judge-run.log` | 第一轮评审运行日志 |
| `docs/evidence/raw/judge-core-v6/v6-sample/round2/rule-audit.json` | 第二轮守卫复核结果 + 130 条对齐后规则分与逐条 Δ |
| `docs/evidence/raw/judge-core-v6/v6-sample/round2/` | 第二轮评审 meta / 响应（断点续跑，通道阻断前完成 26 条） |

> 目录命名说明：旧目录 `docs/evidence/raw/judge-core-v6/` 下保存的是**上一轮 v5 那批**样本与响应（目录名沿用历史，内容实为 v5）；本次 v6 样本统一放在其下 `v6-sample/` 子目录，两套数据不混放。

## 11. 预算记录

- 评审调用：**130 次**（与最终有效样本量一致）；首轮 3 次瞬时传输失败后直连重试成功，失败调用不计入成功 usage。
- Token 消耗（按供应商返回 usage 口径）：输入 **97,987**，输出 **72,629**，合计 **170,616**。
- 过程中未遇到 429 / 403 / quota 拦截；可选 13 条重跑未执行，无额外 token 消耗。
