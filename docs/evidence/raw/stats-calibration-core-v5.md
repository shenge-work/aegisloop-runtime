# 评测统计表（calibration）

- 数据集版本：`core-v5`
- 重采样次数 B：10000；种子：20261204；置信水平：95%；方法：bootstrap-percentile
- 合计：390 次运行，390 次已评分，均值 1.0，成本 n/a

| 家族 | 请求模型 | resolved 版本 | Harness | n | 成功 | 失败 | 已评分 | 均值 | 95% CI | 成本 USD | token |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| deepseek | deepseek-v4-pro | deepseek-v4-pro | h1-basic-v1 | 39 | 39 | 0 | 39 | 1.0 | [1.0000, 1.0000] | n/a | n/a |
| deepseek | deepseek-v4-pro | deepseek-v4-pro | h2-enhanced-v1 | 39 | 39 | 0 | 39 | 1.0 | [1.0000, 1.0000] | n/a | n/a |
| deepseek | deepseek-v4.1-flash | deepseek-v4.1-flash | h1-basic-v1 | 39 | 39 | 0 | 39 | 1.0 | [1.0000, 1.0000] | n/a | n/a |
| deepseek | deepseek-v4.1-flash | deepseek-v4.1-flash | h2-enhanced-v1 | 39 | 39 | 0 | 39 | 1.0 | [1.0000, 1.0000] | n/a | n/a |
| moonshot | kimi-k3 | kimi-k3 | h1-basic-v1 | 39 | 39 | 0 | 39 | 1.0 | [1.0000, 1.0000] | n/a | n/a |
| moonshot | kimi-k3 | kimi-k3 | h2-enhanced-v1 | 39 | 39 | 0 | 39 | 1.0 | [1.0000, 1.0000] | n/a | n/a |
| qwen | qwen4-max | qwen4-max | h1-basic-v1 | 39 | 39 | 0 | 39 | 1.0 | [1.0000, 1.0000] | n/a | n/a |
| qwen | qwen4-max | qwen4-max | h2-enhanced-v1 | 39 | 39 | 0 | 39 | 1.0 | [1.0000, 1.0000] | n/a | n/a |
| zhipu | glm-5.2 | glm-5.2 | h1-basic-v1 | 39 | 39 | 0 | 39 | 1.0 | [1.0000, 1.0000] | n/a | n/a |
| zhipu | glm-5.2 | glm-5.2 | h2-enhanced-v1 | 39 | 39 | 0 | 39 | 1.0 | [1.0000, 1.0000] | n/a | n/a |

说明：成本由运行记录里的 `cost_micros` 换算（USD = micros / 1,000,000），本表不套用自估单价；配额阻塞的运行不计入均值。live 与 calibration 必须分表复算。
