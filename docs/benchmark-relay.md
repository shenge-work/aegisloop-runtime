# 评测走哪个入口：中转站与百炼/魔搭接入

调研时点：2026-12-04。价格与额度均来自官方页面，下单前请再核对一次；本文只记录“为什么这么接”，不复制价目表当合同。

一句话结论：**跑评测默认走阿里云百炼，魔搭只做免费冒烟，AiHubMix 保留为历史矩阵渠道；任何低于官方五折的闭源模型渠道都按红旗处理，不进证据。**

## 一、项目里的接入方式

所有端点都讲 OpenAI Chat Completions 协议，所以只有一个适配器 `infrastructure/models/openai_compat.py`。预设只钉三件最容易写错的事：base_url、默认模型 id、key 所在的环境变量。

| provider | base_url | 默认模型 | key 环境变量 |
| --- | --- | --- | --- |
| `bailian`（默认） | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `deepseek-v4.1-flash` | `DASHSCOPE_API_KEY` |
| `modelscope` | `https://api-inference.modelscope.cn/v1` | `Qwen/Qwen3.8-Flash-Next` | `MODELSCOPE_API_KEY` |
| `aihubmix` | `https://aihubmix.com/v1` | `deepseek-v4.1-flash-1017` | `AIHUBMIX_API_KEY` |
| `deepseek` | `https://api.deepseek.com` | `deepseek-flash` | `DEEPSEEK_API_KEY` |

优先级只有一条：**显式值 > 预设**。命令行 `--base`/`--model` > 环境变量 `LLM_BASE_URL`/`LLM_MODEL` > 预设默认；key 先看 `LLM_API_KEY`，没有才回落到上表对应变量。运行时 `LLM_PROVIDER` 默认仍是 `fake`，本地没有 key 也能跑；只有评测入口默认 `bailian`。

```bash
# 连通性：先列模型（不花钱），再发一次最小请求
scripts/check_provider.py --provider bailian --list
make check-bailian
make check-modelscope      # 只冒烟，别当证据

# 单模型 agent 评测
make benchmark-bailian
PYTHONPATH=src:. .venv/bin/python -m benchmark.runners.live_agent \
  --provider bailian --model qwen3.7-plus --cases composite-report --repeat 2
```

两个 DashScope 渠道（百炼、魔搭）都会带上 `extra_body={"enable_thinking": false}`。这不是省钱小技巧，是口径问题：实测同一句“Reply with pong”，开思考烧掉 6039 个输出 token、耗时 29.7 秒；关思考是 3 个 token、0.8 秒。思考模式若开着，矩阵的每一格成本与延迟都会被放大两个数量级。

**矩阵入口 `matrix.py` 故意不动**：它的 4 家族、96 组计划和 `plan_digest` 已经和单元测试绑死，历史 `matrix-live-32.json` 也是 AiHubMix 口径。混入新渠道会同时改掉“计划摘要”和“历史可比性”，所以 provider 切换只发生在单模型入口，矩阵另开一轮时再整体重建计划。

每次评测的结果 JSON 都写 `provider`、`base_url`、`model`，报告同时记 `provider_response_model`——预设清单是保守的，百炼/魔搭实际可选模型远多于表里四个/两个，所以超出清单只在 stderr 警告，不硬拦。

## 实测记录（2026-12-04，本机真实调用）

| 项目 | 百炼 | 魔搭 |
| --- | --- | --- |
| 登录方式 | 阿里云账号（已登录主账号 gyop…） | 手机号登录（已绑阿里云账号且实名） |
| key 形态 | 控制台新建 `aegisloop-benchmark`，只在创建时显示一次 | 「账号设置 → 访问令牌」新建只读令牌 `aegisloop-benchmark` |
| `/models` 数量 | 193 | 39 |
| 冒烟结果 | `deepseek-v4.1-flash` 0.79s / 60 token | `Qwen/Qwen3.8-Flash-Next` 0.73s / 69 token |
| 失败样本 | — | `deepseek-ai/DeepSeek-V4.1-Flash` 在列表里，但调用返回 400 `has no provider supported` |
| 端点 | 公开 `dashscope.aliyuncs.com` 与业务空间专属域名都可用 | `api-inference.modelscope.cn/v1` |

单 case 的 agent loop 也真跑通了：`research-multistep` 在百炼上 `COMPLETED`、得分 0.6667、2 步、2.5 秒、提交 10 个事件。这条不算证据（只有一格、没有重复），只证明“链路通、评分能落”。

两个坑已在代码里处理：

- **模型 id 不同构**：百炼是扁平 id（`deepseek-v4.1-flash`），魔搭是 `org/Model`（`Qwen/Qwen3.8-Flash-Next`）。抄错就是 404 或 400，所以预设表按渠道各写一份。
- **魔搭列表会骗人**：能列出来不等于能调。DeepSeek 系当前没挂推理服务，冒烟必须用实测可用的模型 id。

## 二、百炼：为什么当默认

- 人民币按 token 后付费，一个 key 同时买到 DeepSeek、Qwen、Kimi、GLM、MiniMax 等，适合个人做横向对比。
- 参考价（北京地域、普通模式、每百万 token 输入/输出）：`deepseek-v4.1-flash` ¥1/¥4、`qwen3.7-plus` ¥2/¥8、`qwen4-max` ¥10/¥30、`kimi` ¥20/¥100；第三方挂载的 siliconflow `deepseek-v3.2` 约 ¥2/¥3。
- 新用户每个模型有 100 万 token 免费额度，90 天，仅北京地域；先用免费额度把链路跑通再充钱。
- batch 调用五折，上下文缓存另有折扣，适合“同一批 case 反复重跑”。
- 坑一：**思考模式输出价翻倍**（`qwen-plus` 普通输出 ¥2，思考模式 ¥8）。评测要固定 `enable_thinking=false`，否则同一模型的成本口径会漂。
- 坑二：**地域价差**，弗吉尼亚的 `qwen4-max` 比北京贵约 9%，报告里要写地域。
- 坑三：模型 id 不是营销名。百炼的 DeepSeek 是 `deepseek-v4.1-flash` / `deepseek-v4-pro`，官方直连才是 `deepseek-flash`，抄错就 404。

## 三、魔搭：免费，但不能当证据

- API-Inference 免费，**非商业用途、无 SLA**，需要绑阿里云账号并实名。
- 额度是“魔粒”：每日约 270（登录 200 + 绑云 50 + 互动 20），按模型规模每次扣 0.5/1/2，折合每天大约 100–200 次调用；超限 429，并发动态限流。
- 模型会上下架，2026-11 实测免费清单 38 个（含 DeepSeek v4/v4.1、Qwen、GLM、Kimi、MiniMax），下个月可能就变。
- 2026-12-04 实测：只读令牌可列 39 个模型；`Qwen/Qwen3.8-Flash-Next` 正常返回，`deepseek-ai/DeepSeek-V4.1-Flash` 返回 `has no provider supported`（列表在，服务没挂）。
- 所以它的定位是**冒烟与协议兼容性验证**：确认 key、base_url、流式与 usage 字段能对上。它不进 `docs/evidence/`，因为“同一条命令明天可能复现不出来”，这违反证据的可复跑红线。

## 四、中转站全景：四类，别只看价格

| 类别 | 代表 | 适合 | 风险 |
| --- | --- | --- | --- |
| 官方直连 | DeepSeek、Anthropic、OpenAI | 基准价、关键结论复核 | 贵，需海外卡 |
| 官方聚合网关 | Cloudflare AI Gateway、LiteLLM、OpenRouter | 统一计费、日志、重试、缓存 | 网关费（Cloudflare 统一计费约 5%）、模型仍走原厂价 |
| 合规转售 | AiHubMix、302.AI、灵芽API | 支付宝付款、开票、跑量 | 价格随汇率与账号池浮动 |
| 灰色低价 | 各种 8 折以下“镜像站” | 不建议 | 账号池、逆向、掉包，结果不可信 |

角色分工建议：AiHubMix 当主力（项目历史数据就在这），302.AI 当备胎，OpenRouter 做抽检，硅基流动跑量，Anthropic/DeepSeek 官方做基准校准；Cloudflare AI Gateway 或 LiteLLM 当前置网关，负责日志与限流。**识别红旗只需一条：闭源模型明显低于官方五折，基本可以判定不是正路。**

## 五、成本怎么估

按历史 32 组真实矩阵 `$0.164997` 推算，一组 case 的模型成本约 `$0.005`；一个 case 粗估 3 万输入 + 3 千输出 token。换成百炼 `deepseek-v4.1-flash`（¥1/¥4）：单 case 约 ¥0.04，96 组约 ¥4，加上重试与思考模式也在一顿外卖范围内。这只用于预算量级，不是报价：真实 token 数看结果 JSON 的 usage。

省钱顺序：先用免费额度 → `--cases` 只跑探针 case → 确认能完成再扩 `--repeat` → 最后才跑全矩阵。别一上来就 96 组。

## 六、双平台交叉验证

同一模型在两个渠道各跑一次，比较三件事：

1. `provider_response_model` 是否真的是同一个底层模型（掉包会在这里露馅）。
2. 同一 case 的 `score` 是否一致；不一致先怀疑思考模式、temperature、max_tokens 被渠道改过。
3. `usage` 的 input/output token 比例是否合理；差太多说明渠道加了系统提示或截断。

只作为“渠道可信度抽检”，不把两个渠道的分数混进同一张均值表。

## 七、故障排查

| 现象 | 大概率原因 | 处理 |
| --- | --- | --- |
| 401 | key 不在对应变量里 | 用 `LLM_API_KEY` 或预设指定的变量；`--provider` 与 key 要对上 |
| 404 `model not found` | 抄了别家的模型 id | 查本文映射表；`deepseek-v4.1-flash-1017` 是 AiHubMix 口径 |
| 429 | 魔搭魔粒用完 / 百炼并发限流 | 降并发、加 `--delay`；魔搭隔天再来 |
| 输出价突然翻倍 | 思考模式被打开 | 请求里显式关闭 thinking，报告记模式 |
| 分数忽高忽低 | 渠道改了 temperature 或截断 | 固定参数，记录 `provider_response_model` 与 usage |

## 八、证据红线

- 能进 `docs/evidence/` 的：百炼、AiHubMix、官方直连，且命令、模型 id、日期、结果 JSON 齐全。
- 只做冒烟的：魔搭（免费、无 SLA、模型上下架）。
- 永不进证据的：低于官方五折的灰色渠道、来源不明的“免费 GPT/Claude”站。

## 参考

- 百炼模型价格：<https://help.aliyun.com/zh/model-studio/model-pricing>
- 百炼控制台文档：<https://bailian.console.aliyun.com/cn-beijing?tab=doc#/doc>
- 魔搭 API-Inference 限制：<https://www.modelscope.ai/docs/model-service/API-Inference/limits>
- 魔搭额度说明：<https://modelscope.cn/posts/438383>
- AiHubMix 与 OpenRouter 对比：<https://aihubmix.com/blog/zh-CN/aihubmix-vs-openrouter-2026-an-openrouter-alternative-without-the-5-5-credit-fee>
- Cloudflare AI Gateway 计费：<https://developers.cloudflare.com/ai-gateway/reference/pricing/>
