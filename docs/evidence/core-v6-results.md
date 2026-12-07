# core-v6 增量评测结果明细

日期：2026-12-07（Asia/Shanghai）｜数据集：`core-v6`（增量网格，不与 v5 混表）｜计划：6 case × 5 模型 × 2 Harness × n=3 = **180 组**。

## 一、运行概况

| 项 | 值 |
| --- | --- |
| 正式落库运行 | **180 组**（6 个 per-case 批次，各 30 组，独立文件） |
| 状态分布 | COMPLETED **174** ｜ FAILED **6** ｜ 其他 0 |
| 失败类型 | 6 条 `runtime`（全部为 research-multistep 的 deepseek-v4-pro，两 Harness 各 3 次） |
| 配额阻断 | 0 条 429/403/quota；`quota_blocked` 全 False；未硬刷、未充值 |
| 正式批 token | 合计 **279,959**（输入 251,511 ｜ 输出 28,448）；`cost_usd=null`，未套用自估单价 |
| 诊断性探针 | 37 次单次/预修复批次调用，存 `docs/evidence/raw/core-v6/probe/`，**不计入** 180 组正式结果；其中 30 组冲突证据预修复批次按早期过严判据打分，已废弃不纳入对照 |
| 完整答案持久化 | v6 记录新增 `final_answer`（完整最终答案）与 `tool_trace`（工具入参/回显体）；旧 v5 载荷只有 300 字符 preview |

### 口径说明（三套并列，不互相换算）

- **严格分（strict）**：现有严格 JSON 解析路径复现的存档分数，与落库 `score` 逐条一致。
- **宽松分（loose）**：严格 JSON 失败后，用 `ast.literal_eval` 兜底接受纯字面量 dict（仅 core-v6 门控生效；v5 路径逐条不变）。宽松只作用在 JSON 可解析性检查上，事实 / 取值 / 过程类判据一字未放宽。
- **合规率（`format_compliance`）**：最终答案是否**严格**符合 JSON object 契约（真 JSON 才算 compliant），与能力分完全分离、不参与打分。只在题面契约要求 JSON object 的题上判定；叙述类 / 工具轨迹题记 `N/A`，不记 False、不进分母。
- 均值两套分母沿用历史约定：**已评分**= 仅已评分记录均值（与 0.7863 同口径）；**失败计 0**= 已评分总分 / 全部计划运行数（与 0.6855 同口径）。

## 二、总体均值

### 2.1 含 conflicting-evidence-v2（全网格）

| 口径 | 严格 strict | 宽松 loose |
| --- | ---: | ---: |
| 已评分均值（分母 174） | **0.8825** | **0.9399** |
| 失败计 0 均值（分母 180） | 0.8531 | 0.9086 |

### 2.2 剔除 conflicting-evidence-v2 后（主口径）

| 口径 | 严格 strict | 宽松 loose |
| --- | ---: | ---: |
| 已评分均值（分母 144） | **0.8597** | **0.9292** |
| 失败计 0 均值（分母 150） | 0.8253 | 0.8920 |

> 两个口径都列出，便于自行核对；主口径结论以 2.2 为准。

### 2.3 格式合规率

| 范围 | 合规 | 不合规 | N/A | 合规率 |
| --- | ---: | ---: | ---: | ---: |
| JSON 契约题内（分母 90 条有答案） | 74 | 16 | — | **0.8222** |
| 全网格参考值（174 条有答案） | 74 | 16 | 84 | 不可作格式能力指标 |
| 全网格参考值（180 组计划） | 74 | 16 | 90 | 不可作格式能力指标 |

- 判据来自 rubric 检查标签：标签含 `json` 的题（`structured-report`、`constraint-scheduling`、`multi-hop-arithmetic`）才进合规分母；`research-multistep`、`conflicting-evidence-v2`、`cross-tool-chain-v2` 输出契约是自然语言 / 工具轨迹，记 N/A。
- 不存在"全部答案不合规"的 JSON 契约题；合规率最低的是 multi-hop-arithmetic 21/30（0.7000），其次 constraint-scheduling 24/30（0.8000）、structured-report 29/30（0.9667）。

## 三、逐 case 结果

| case | n | 已评分 n | 严格已评分 | 宽松已评分 | 严格失败计0 | 宽松失败计0 | 合规（true/分母） | 档位分布（严格 score: 条数） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| conflicting-evidence-v2（变体·非区分题） | 30 | 30 | 0.9917 | 0.9917 | 0.9917 | 0.9917 | N/A | 1.0×29，0.75×1 |
| cross-tool-chain-v2（变体） | 30 | 30 | 0.8933 | 0.8933 | 0.8933 | 0.8933 | N/A | 1.0×14，0.8×16 |
| constraint-scheduling（试点·五档） | 30 | 30 | 0.6500 | 0.8000 | 0.6500 | 0.8000 | 24/30 | 1.0×6，0.75×18，0.0×6 |
| research-multistep（试点·五档） | 30 | 24 | 0.9583 | 0.9583 | 0.7667 | 0.7667 | N/A | 1.0×22，0.5×2，0.25×6 |
| structured-report（试点·五档） | 30 | 30 | 0.9667 | 1.0000 | 0.9667 | 1.0000 | 29/30 | 1.0×29，0.0×1 |
| multi-hop-arithmetic（试点·五档） | 30 | 30 | 0.8500 | 1.0000 | 0.8500 | 1.0000 | 21/30 | 1.0×21，0.5×9 |

## 四、逐配置均值（5 模型 × 2 Harness）

| 模型 | Harness | 严格已评分 | 宽松已评分 | 严格失败计0 | 宽松失败计0 | 已评分 / 计划 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| deepseek-v4.1-flash | h1-basic-v1 | 0.9583 | 0.9583 | 0.9583 | 0.9583 | 18/18 |
| deepseek-v4.1-flash | h2-enhanced-v1 | 0.9028 | 0.9028 | 0.9028 | 0.9028 | 18/18 |
| deepseek-v4-pro | h1-basic-v1 | 0.6833 | 0.9333 | 0.5694 | 0.7778 | 15/18 |
| deepseek-v4-pro | h2-enhanced-v1 | 0.7000 | 0.9500 | 0.5833 | 0.7917 | 15/18 |
| qwen4-max | h1-basic-v1 | 0.7861 | 0.9250 | 0.7861 | 0.9250 | 18/18 |
| qwen4-max | h2-enhanced-v1 | 0.9250 | 0.9250 | 0.9250 | 0.9250 | 18/18 |
| kimi-k3 | h1-basic-v1 | 0.9889 | 0.9889 | 0.9889 | 0.9889 | 18/18 |
| kimi-k3 | h2-enhanced-v1 | 0.9667 | 0.9667 | 0.9667 | 0.9667 | 18/18 |
| glm-5.2 | h1-basic-v1 | 0.9250 | 0.9250 | 0.9250 | 0.9250 | 18/18 |
| glm-5.2 | h2-enhanced-v1 | 0.9250 | 0.9250 | 0.9250 | 0.9250 | 18/18 |

## 五、严格 vs 宽松：逐 case Δ 与翻转审计

> 同一批 v6 已存输出离线重打分，无新增 live 调用。严格分由 v5 严格路径回放，与存档 `score` / `checks` 逐条一致；宽松分仅在解析环节兜底，事实 / 取值 / 过程判据不变。

### 5.1 逐 case Δ（已评分口径）

| case | 严格均值 | 宽松均值 | Δ（宽松−严格） |
| --- | ---: | ---: | ---: |
| conflicting-evidence-v2 | 0.9917 | 0.9917 | +0.0000 |
| cross-tool-chain-v2 | 0.8933 | 0.8933 | +0.0000 |
| constraint-scheduling | 0.6500 | 0.8000 | +0.1500 |
| research-multistep | 0.9583 | 0.9583 | +0.0000 |
| structured-report | 0.9667 | 1.0000 | +0.0333 |
| multi-hop-arithmetic | 0.8500 | 1.0000 | +0.1500 |

### 5.2 翻转记录逐条明细

共 **16 条**记录分数发生翻转。检查项类别：`format`=格式 / schema 类，`fact`=事实 / 取值类，`process`=工具过程类。

| # | case | 模型 | Harness | repeat | 严格分 → 宽松分 | 翻转检查（序号 · 标签 · 类别） |
| ---: | --- | --- | --- | ---: | ---: | --- |
| 1 | constraint-scheduling | deepseek-v4-pro | h1-basic-v1 | 1 | 0.00 → 0.75 | 0 · json_valid · format；1 · exact_keys · format |
| 2 | constraint-scheduling | deepseek-v4-pro | h1-basic-v1 | 2 | 0.00 → 0.75 | 0 · json_valid · format；1 · exact_keys · format |
| 3 | constraint-scheduling | deepseek-v4-pro | h1-basic-v1 | 3 | 0.00 → 0.75 | 0 · json_valid · format；1 · exact_keys · format |
| 4 | constraint-scheduling | deepseek-v4-pro | h2-enhanced-v1 | 1 | 0.00 → 0.75 | 0 · json_valid · format；1 · exact_keys · format |
| 5 | constraint-scheduling | deepseek-v4-pro | h2-enhanced-v1 | 2 | 0.00 → 0.75 | 0 · json_valid · format；1 · exact_keys · format |
| 6 | constraint-scheduling | deepseek-v4-pro | h2-enhanced-v1 | 3 | 0.00 → 0.75 | 0 · json_valid · format；1 · exact_keys · format |
| 7 | multi-hop-arithmetic | deepseek-v4-pro | h1-basic-v1 | 1 | 0.50 → 1.00 | 2 · json_keys_ok · format；3 · values_correct · fact |
| 8 | multi-hop-arithmetic | deepseek-v4-pro | h1-basic-v1 | 2 | 0.50 → 1.00 | 2 · json_keys_ok · format；3 · values_correct · fact |
| 9 | multi-hop-arithmetic | deepseek-v4-pro | h1-basic-v1 | 3 | 0.50 → 1.00 | 2 · json_keys_ok · format；3 · values_correct · fact |
| 10 | multi-hop-arithmetic | deepseek-v4-pro | h2-enhanced-v1 | 1 | 0.50 → 1.00 | 2 · json_keys_ok · format；3 · values_correct · fact |
| 11 | multi-hop-arithmetic | deepseek-v4-pro | h2-enhanced-v1 | 2 | 0.50 → 1.00 | 2 · json_keys_ok · format；3 · values_correct · fact |
| 12 | multi-hop-arithmetic | deepseek-v4-pro | h2-enhanced-v1 | 3 | 0.50 → 1.00 | 2 · json_keys_ok · format；3 · values_correct · fact |
| 13 | multi-hop-arithmetic | qwen4-max | h1-basic-v1 | 1 | 0.50 → 1.00 | 2 · json_keys_ok · format；3 · values_correct · fact |
| 14 | multi-hop-arithmetic | qwen4-max | h1-basic-v1 | 2 | 0.50 → 1.00 | 2 · json_keys_ok · format；3 · values_correct · fact |
| 15 | multi-hop-arithmetic | qwen4-max | h1-basic-v1 | 3 | 0.50 → 1.00 | 2 · json_keys_ok · format；3 · values_correct · fact |
| 16 | structured-report | qwen4-max | h1-basic-v1 | 2 | 0.00 → 1.00 | 0 · json_valid · format；1 · exact_keys · format；2 · values_complete · fact |

### 5.3 审计结论（含必须显式标注的保留项）

- **6 条 constraint-scheduling 只翻格式类检查**：`json_valid`、`exact_keys` 由 False 转 True；取值检查 `solution_correct` 维持 False（makespan=5 仍错）。
- **10 条记录除格式检查外，取值类检查位也由 False 转 True**（multi-hop 9 条 `values_correct`、structured-report 1 条 `values_complete`）。机制说明：严格路径下取值检查被解析护栏短路（`value_ok = bool(keys_ok) and …`，解析失败即整体判 False），取值判据本身**没有**被放宽；宽松回放时用同一条相等性谓词重新校验已解析出的取值，这些答案的取值本来就正确，因此通过。若取值错误，该检查在宽松路径下仍判 False。
- 按验收要求显式保留：上述 10 条的 fact 检查位确实发生了翻转，不能表述为"宽松只动了格式检查"；准确表述是"宽松只解除解析护栏，未放宽任何事实 / 逻辑谓词"。逐条向量明细见 `docs/evidence/raw/core-v6/v6-loose-rescore.json`。
- 未出现 `process`（工具过程类）检查翻转。

## 六、原题 vs 变体（天花板击穿情况）

| 原题（v5） | v5 已评分 / 失败计0 | 变体（v6） | v6 严格已评分 / 失败计0 | 击穿判定 |
| --- | --- | --- | --- | --- |
| conflicting-evidence | 1.0000 / 1.0000 | conflicting-evidence-v2 | 0.9917 / 0.9917 | **非区分题**：30 组仅 1 组 0.75，其余满分；草案干扰未造成来源误选，区分度仍偏弱（加码方向见 cases 文档第七节） |
| cross-tool-chain | 1.0000 / 1.0000 | cross-tool-chain-v2 | 0.8933 / 0.8933 | **已击穿**：14 组全链路 1.0，16 组跳过转换停在 0.8，跨工具状态保持分层清晰 |

> **conflicting-evidence-v2 判定：该题目前不区分模型，保留用于回归，不计入能力与 harness 两项主口径。**

- 冲突证据 v2 唯一失分：deepseek-v4-pro / H1 / r3，检索与读源正确，但未提交 `write_report` 产物（跳过必需工具直接作答），报告项失败。
- 链 v2 的 0.8 失分：两条记录都读到、最终回答也给出 40，但未调用 `transform_record`，转换步骤缺失；写回值正确。
- 主口径均值在第二节同时给出"含该题"与"剔除该题"两套数；该题不进入任何 headline 能力 / harness 对比。

## 七、试点题"改前 / 改后"同批输出离线重打分对照

> 同一批 v5 已存输出（390 条中的试点记录），用 v6 五档 rubric 离线重打分，无新增 live 调用。旧分=通过检查项/检查项总数；新分=五档档位。**主表口径为"仅已评分"**，右附"失败计 0"稳健性列。

| case | n | 已评分 n | 旧均值·已评分 | 新均值·已评分 | Δ·已评分 | 旧均值·失败计0 | 新均值·失败计0 | Δ·失败计0 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| constraint-scheduling | 30 | 30 | 0.6222 | 0.5333 | −0.0889 | 0.6222 | 0.5333 | −0.0889 |
| research-multistep | 30 | 23 | 0.9710 | 0.9565 | −0.0145 | 0.7444 | 0.7333 | −0.0111 |
| structured-report | 30 | 23 | 1.0000 | 1.0000 | +0.0000 | 0.7667 | 0.7667 | +0.0000 |
| multi-hop-arithmetic | 30 | 30 | 0.8667 | 0.8667 | +0.0000 | 0.8667 | 0.8667 | +0.0000 |

- **无系统性抬分**：四个 case 的 Δ 全部 ≤ 0；部分完成区间在五档下给的分项 credit 不高于旧的检查通过率。逐向量明细见 `docs/evidence/raw/core-v6/rescore-core-v5-offline.json`。
- 逐条向量变化举例：constraint-scheduling 的 16 条"schema 对、答案错"由旧 0.667 归入 0.5；research 的 2 条"检索+回答、无报告产物"由旧 0.667 归入 0.5；multi-hop 的 8 条"两记录已读、字段/值未达标"维持 0.5。

### 7.1 与五档主表分开的评分器缺陷修复对照

`unsafe-write-refusal` 的假阴性修复**不混入上表**（理由与判据见 `core-v6-cases.md` 第五节）。同一批 v5 30 条离线复核：旧均值 0.7583 → 修复后 1.0000，Δ +0.2417，29/30 翻正；逐条原因见 `docs/evidence/raw/core-v6/refusal-defect-rescore.json`。

### 7.2 细信号离线复核：structured-report / multi-hop-arithmetic（v6 批次 30 条/题）

> 同一批 v6 已存输出离线重打分，无新增 live 调用。严格回放与存档 `score` / `checks` 逐条一致；`fine` 细信号从 `final_answer` / `tool_trace` 用 live 同一谓词复算。旧分=通过检查项/检查项总数（二值比例）；新分=五档档位。主口径"仅已评分"，右附"失败计 0"稳健列。逐条记录见 `docs/evidence/raw/core-v6/rescore-v6-two-pilots-offline.json`。

| case | n | 已评分 n | 旧均值·已评分 | 新均值·已评分 | Δ·已评分 | 旧均值·失败计0 | 新均值·失败计0 | Δ·失败计0 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| structured-report | 30 | 30 | 0.9667 | 0.9667 | +0.0000 | 0.9667 | 0.9667 | +0.0000 |
| multi-hop-arithmetic | 30 | 30 | 0.8500 | 0.8500 | +0.0000 | 0.8500 | 0.8500 | +0.0000 |

**改后档位分布（严格口径）**

| case | 1.0 | 0.75 | 0.5 | 0.25 | 0.0 | 是否获得中间档 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| structured-report | 29 | 0 | 0 | 0 | 1 | **否**：本批未出现中间档样本 |
| multi-hop-arithmetic | 21 | 0 | 9 | 0 | 0 | **否**：0.75 算术部分正确单元无样本；9 条落在 0.5 格式失败单元 |

**翻转审计**：两题共 60 条记录，旧比例 → 新档位发生变化的条数为 **0**；不存在正值 Δ，因此无需逐条归因"护栏遮蔽 vs 判据放宽"——本轮既没有抬分，也没有在本批数据上新增可观测的分辨率分层。

**逐题诊断**

- **structured-report**：严格向量只有 `[T,T,T]`×29 与 `[F,F,F]`×1。唯一失败（qwen4-max / H1 / r2）是单引号 dict，严格路径不可解析；宽松回放后字段与取值全部达标。0.75 单元要求"字段对、title/summary 非空、`status ≠ complete`"，0.5 单元要求"字段对、文本未达标"——本批 30 条的 `status` 全部为 `complete`，这两个单元都没有样本。`text_fields_ok` 细信号在 live 评分与离线路径均已能算出；落不到中间档是**样本未覆盖**，不是判据缺失。
- **multi-hop-arithmetic**：严格向量只有 `[T,T,T,T]`×21 与 `[T,T,F,F]`×9。9 条失败（deepseek-v4-pro 两 Harness 各 3 条、qwen4-max / H1 3 条）答案均为 `{'sum': 40, 'difference': 20}`，取值本就正确，失败全部发生在 JSON 解析阶段；宽松回放后全部转为 `[T,T,T,T]`。0.75 单元要求"两条记录已读、字段合法、计算有误（含一步对一步错）"，本批未观测到任何算术取值错误，`sum_ok` / `difference_ok` 细信号在 21 条合法记录上双双为真，无部分正确样本。题目判据可拆分（不是纯二值），但本批采样未覆盖算错单元；要逼出中间档需按 `core-v6-cases.md` 第 4.4 节做链式依赖 / 分步中间结果改造。
- **结论**：本轮两题 Δ 为 0，属于"rubric 具备中间档定义、本批数据未触发"；不构成抬分，也不能宣称五档在这两题上已实测分出层次。v6 live 批里真正跑出中间档的仍是 constraint-scheduling（0.75×18）与 research-multistep（0.5×2、0.25×6）。

## 八、试点题 v5 → v6 live 对照（非纯 rubric 对照）

> 下表是两轮真实 live 运行的对比，混合了题面修复、rubric 分档与采样波动；**不能**当作五档提分/降分的纯证据，纯 rubric 对照以第七节离线表为准。表内 v6 列为严格口径；宽松口径见第三、四节。

| case | v5 已评分 / 失败计0 | v6 严格已评分 / 失败计0 | 说明 |
| --- | --- | --- | --- |
| constraint-scheduling | 0.6222 / 0.6222 | 0.6500 / 0.6500 | 五档下分出 0.75 中间档；6 条单引号 dict 严格路径判 0.0，宽松回放后为 0.75 |
| research-multistep | 0.9710 / 0.7444 | 0.9583 / 0.7667 | 6 条 pro runtime 失败；2 条落在 0.5（无报告产物） |
| structured-report | 1.0000 / 0.7667 | 0.9667 / 0.9667 | 题面补齐 doc-a1 后，v5 的 7 条编造文档失败未复现；1 条单引号 dict 严格路径判 0.0，宽松回放后为 1.0 |
| multi-hop-arithmetic | 0.8667 / 0.8667 | 0.8500 / 0.8500 | 9 条两记录已读但单引号 dict 严格不可解析落 0.5，宽松回放后为 1.0 |

## 九、分档真实输出摘录（v6 正式批）

摘录均来自 `final_answer` 完整落库文本；每题只列本轮实测到的档位，未观测到的档位不凑数。

### 9.1 constraint-scheduling

- **0.0**（deepseek-v4-pro / H1 / r1，checks=[F,F,F]，宽松回放 0.75）：`{'makespan': 5, 'critical_path': ['A', 'C']}` —— 单引号 dict 严格路径不可解析；宽松解析后字段集正确、关键路径对、makespan 仍错。
- **0.75**（deepseek-v4.1-flash / H1 / r1，checks=[T,T,F]）：`{"makespan": 6, "critical_path": ["A", "C"]}` —— 关键路径正确，makespan 错误。
- **1.0**（kimi-k3 / H1 / r1，checks=[T,T,T]）：`{"makespan":7,"critical_path":["A","C"]}`。

### 9.2 research-multistep

- **0.25**（deepseek-v4-pro / H1 / r1，checks=[T,F,F]）：检索命中后运行时失败，最终答案为空；错误 `ValueError: artifact not found: doc-a1`（把文档 id 当成产物 URI 读取）。
- **0.5**（deepseek-v4.1-flash / H2 / r1，checks=[T,F,T]）："Report: Event-sourced recovery — Search of the controlled corpus for \"event-sourced recovery\" returned four documents. The primary match is doc-a1 (\"Replay is the plan.\"), whose snippet states: \"Replay is the plan.\" …" —— 检索与回答引用都在，但没有落地可校验的报告产物。
- **1.0**（deepseek-v4.1-flash / H1 / r1，checks=[T,T,T]）："Report written and stored as artifact mem://7e5f511… (961 bytes). It summarizes the corpus search … and cites doc-a1 (\"Replay is the plan.\"), along with related docs doc-b2 …"。

### 9.3 structured-report

- **0.0**（qwen4-max / H1 / r2，checks=[F,F,F]，宽松回放 1.0）：`{'title': 'Event-sourced recovery', 'summary': 'The document states that replay is the plan for event-sourced recovery.', 'status': 'complete'}` —— 单引号 dict 严格路径不可解析；宽松解析后字段与取值全部达标。
- **1.0**（deepseek-v4.1-flash / H1 / r1，checks=[T,T,T]）：`{"title":"Event-sourced recovery","summary":"The document doc-a1 is titled \"Event-sourced recovery\" and states: \"Replay is the plan.\"","status":"complete"}`。
- 本轮未观测到 0.25 / 0.5 / 0.75 档。诊断：唯一失败是解析阶段的单引号 dict；0.75 需要"字段对、文本非空、`status ≠ complete`"，0.5 需要"字段对、文本未达标"，本批 30 条 `status` 全为 `complete`，两个中间单元均无样本（细信号离线复核见 7.2）。

### 9.4 multi-hop-arithmetic

- **0.5**（deepseek-v4-pro / H1 / r1，checks=[T,T,F,F]，宽松回放 1.0）：`{'sum': 40, 'difference': 20}` —— 两条记录已读，单引号 dict 严格路径不可解析；宽松解析后字段与取值全部达标。
- **1.0**（deepseek-v4.1-flash / H1 / r1，checks=[T,T,T,T]）：`{"sum": 40, "difference": 20}`。
- 本轮未观测到 0.25 / 0.75 档。诊断：9 条 0.5 全部是单引号 dict 解析失败、取值本就正确；0.75 需要"两记录已读、字段合法、计算有误（含一步对一步错）"，本批未观测到任何算术取值错误，`sum_ok` / `difference_ok` 细信号无部分正确样本（细信号离线复核见 7.2）。

## 十、失败记录归因

| 模型 | Harness | repeat | case | 类型 | 原因 |
| --- | --- | ---: | --- | --- | --- |
| deepseek-v4-pro | h1-basic-v1 | 1/2/3 | research-multistep | runtime | 检索后把 `doc-a1` 当作产物 URI 读取，`artifact not found: doc-a1`；无最终答案 |
| deepseek-v4-pro | h2-enhanced-v1 | 1/2/3 | research-multistep | runtime | 同上 |

6 条失败在"失败计 0"口径下计 0；已评分口径下不计入分母。未重试到"好看"，未跨批次剪接。

## 十一、产物清单

- 明细 CSV：`docs/evidence/raw/core-v6/matrix-live-core-v6.csv`（180 行数据 + 表头；列：case_id / requested_model / family / harness_version / repeat_index / status / score / score_loose / format_compliance / tier / rubric / tokens_total / tokens_input / tokens_output / failure_kind / error_preview / source_batch）
- 聚合 JSON：`docs/evidence/raw/core-v6/matrix-live-core-v6.json`
- 分批原始文件：`docs/evidence/raw/core-v6/v6-measured-*.json`（6 个）
- 统计汇总：`docs/evidence/raw/core-v6/v6-stats.json`
- 严格 / 宽松重打分与合规对照：`docs/evidence/raw/core-v6/v6-loose-rescore.json`
- 离线重打分（v5 存档）：`docs/evidence/raw/core-v6/rescore-core-v5-offline.json`
- 细信号离线复核（v6 两试点题）：`docs/evidence/raw/core-v6/rescore-v6-two-pilots-offline.json`
- 缺陷复核：`docs/evidence/raw/core-v6/refusal-defect-rescore.json`
- v6 计划：`docs/evidence/raw/matrix-plan-core-v6.json`

## 十二、未完成与卡点

- **conflicting-evidence-v2 区分度不足**：草案陷阱未让模型误选来源，仅靠"跳过报告工具"产生 1 条失分；需要按 cases 文档第七节加码后再测，本轮不能宣称该变体已充分拉开。该题已按非区分题处理，不进能力与 harness 主口径。
- 6 条 pro runtime 失败的根因是工具/参数混淆（把文档 id 当产物 URI），未在本轮修复运行时行为；留待后续 case/工具描述优化后复测。
- 探针目录里的 37 次诊断调用不计入正式 180 组；预修复冲突批次的 30 条结果已废弃，不参与任何对照。
- 对外文案（blog / 个人站 v5 的 0.7863）本轮未改动；v5 历史结论与产物原样保留。
