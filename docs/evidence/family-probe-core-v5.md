# core-v5 模型家族探针结论

日期：2026-12-04（Asia/Shanghai）｜provider：`bailian`｜base：`https://dashscope.aliyuncs.com/compatible-mode/v1`｜原始记录：[`raw/family-probe-core-v5.json`](./raw/family-probe-core-v5.json)（37 行）

## 一、结论先行

- 首轮在百炼上跑通 **3 个真实家族**：deepseek、qwen、moonshot(kimi)；二轮补测后 **智谱 GLM 成为第 4 个真实开通家族**，入选模型 `glm-5.2`。
- 其余被拒模型分三类：**400 商品未开通**（product is not activated）、**403 无权限/未购买**、**404 模型不存在**。被拒原因在百炼账号侧商品开通，不是评测代码或请求参数写错。
- 探针只发最小 completion（`max_tokens=8`，`enable_thinking=false`），记录 HTTP 状态、错误码、resolved 模型与延时；usage 仅作配额消耗，**不折算单价**。

## 二、已开通（HTTP 200）

| 请求模型 | resolved | 说明 |
| --- | --- | --- |
| `deepseek-v4.1-flash` | `deepseek-v4.1-flash` | 入选矩阵（deepseek 档 1） |
| `deepseek-v4-pro` | `deepseek-v4-pro` | 入选矩阵（deepseek 档 2） |
| `qwen4-max` | `qwen4-max` | 入选矩阵（qwen） |
| `kimi-k3` | `kimi-k3` | 入选矩阵（moonshot） |
| `glm-5.2` | `glm-5.2` | 入选矩阵（zhipu，二轮补跑） |
| `glm-5` | `glm-5` | 可调通，未入选 |
| `glm-5.1` | `glm-5.1` | 可调通，未入选 |

> `glm-5`、`glm-5.1` 虽 200，但本轮矩阵只取 `glm-5.2`；未用同家族其他档位凑数。

## 三、未开通 / 不可用

### 3.1 HTTP 400：商品未开通或参数受限

| 请求模型 | 错误码 | 备注 |
| --- | --- | --- |
| `ZHIPU/GLM-5`、`ZHIPU/GLM-5.1`、`ZHIPU/GLM-5.2`、`ZHIPU/GLM-5.3`、`ZHIPU/GLM-5.3-Flash`、`ZHIPU/GLM-5.3-FlashX`、`ZHIPU/GLM-5.4` | `invalid_parameter_error` / `InvalidParameter` | product is not activated |
| `MiniMax/MiniMax-M2.1`、`M2.5`、`M2.7`、`M3`、`M3.1-Flash` | `invalid_parameter_error` | product is not activated |
| `stepfun/step-3.7-flash`、`step-5`、`step-5-preview` | `invalid_parameter_error` / `InvalidParameter` | product is not activated |
| `Xing/Xing4.1-Preview` | `InvalidParameter` | product is not activated |
| `antdigital/Ling-3.1-flash` | `InvalidParameter` | product is not activated |
| `xiaomi/mimo-v2.6-pro-ultraspeed` | `invalid_parameter_error` | product is not activated |
| `unisound/unisound-u2` | `invalid_parameter_error` | product is not activated |
| `glm-5.3`、`glm-5.3-prime` | `invalid_parameter_error` | `InternalError.Algo.InvalidParameter`：`enable_thinking` 取值受限 |

### 3.2 HTTP 403：无权限 / 未购买

| 请求模型 | 错误码 | 备注 |
| --- | --- | --- |
| `glm-5.4` | `access_denied` | Access denied |
| `cmaas-glm-5.3` | `AccessDenied.Unpurchased` | 未购买对应模型 |

### 3.3 HTTP 404：模型不存在

`baichuan-v3`、`Baichuan/Baichuan3-Turbo`、`yi-large`、`01-ai/yi-large`、`hunyuan-pro`、`hunyuan-turbo`、`Tencent/Hunyuan-Large`，错误码均 `model_not_found`：该 id 在中继上不存在或无权访问。

## 四、限制方与下一步

- **谁限制**：400 `product is not activated` 与 403 `Unpurchased/access_denied` 都是**百炼账号侧商品未开通/未购买**，需要在阿里云百炼控制台为对应模型商品开通权限后再调；评测侧请求格式与密钥均正常（同账号下 deepseek/qwen/kimi/glm-5.2 可 200）。
- 404 是模型 id 在中继上不存在，换 org/model 写法也不可用，需以 `/models` 列表为准。
- **下一步**：若要补齐第 5+ 家族，先在百炼控制台开通对应商品 → 用 `benchmark.runners.family_probe` 复测 200 → 跑 6 组敏感 case smoke → 再放开全量；任何 400/403/429 立即停，不硬刷、不充值绕过。

## 五、口径说明

- 探针表与 live 网格分属两步：探针只判断「能不能调通」，不产生模型质量分数。
- 已通模型的最小探针 usage 记录在原始 JSON 的 `usage` 字段；历史拒绝行无 usage 字段，属正常缺失。
- 本表不套用任何自估单价；百炼响应无成本字段，成本在 live 表里记 `null`。
