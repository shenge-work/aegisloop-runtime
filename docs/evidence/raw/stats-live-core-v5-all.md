# 评测统计表（live）

- 数据集版本：`core-v5`
- 重采样次数 B：10000；种子：20261204；置信水平：95%；方法：bootstrap-percentile
- 合计：390 次运行，340 次已评分，均值 0.7863，成本 n/a

| 家族 | 请求模型 | resolved 版本 | Harness | n | 成功 | 失败 | 已评分 | 均值 | 95% CI | 成本 USD | token |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| deepseek | deepseek-v4-pro | deepseek-v4-pro | h1-basic-v1 | 39 | 28 | 11 | 28 | 0.4821 | [0.3304, 0.6429] | n/a | 64645 |
| deepseek | deepseek-v4-pro | deepseek-v4-pro | h2-enhanced-v1 | 39 | 36 | 3 | 36 | 0.8542 | [0.7500, 0.9444] | n/a | 48513 |
| deepseek | deepseek-v4.1-flash | deepseek-v4.1-flash | h1-basic-v1 | 39 | 31 | 8 | 31 | 0.6022 | [0.4597, 0.7446] | n/a | 71205 |
| deepseek | deepseek-v4.1-flash | deepseek-v4.1-flash | h2-enhanced-v1 | 39 | 36 | 3 | 36 | 0.9329 | [0.8889, 0.9722] | n/a | 51644 |
| moonshot | kimi-k3 | kimi-k3 | h1-basic-v1 | 39 | 30 | 9 | 30 | 0.7083 | [0.5500, 0.8500] | n/a | 73389 |
| moonshot | kimi-k3 | kimi-k3 | h2-enhanced-v1 | 39 | 39 | 0 | 39 | 0.9551 | [0.8974, 0.9936] | n/a | 57261 |
| qwen | qwen4-max | qwen4-max | h1-basic-v1 | 39 | 35 | 4 | 35 | 0.5857 | [0.4524, 0.7167] | n/a | 100792 |
| qwen | qwen4-max | qwen4-max | h2-enhanced-v1 | 39 | 36 | 3 | 36 | 0.9606 | [0.9259, 0.9907] | n/a | 61782 |
| zhipu | glm-5.2 | glm-5.2 | h1-basic-v1 | 39 | 30 | 9 | 30 | 0.6667 | [0.5194, 0.8083] | n/a | 70557 |
| zhipu | glm-5.2 | glm-5.2 | h2-enhanced-v1 | 39 | 39 | 0 | 39 | 0.9551 | [0.9209, 0.9850] | n/a | 53646 |

说明：成本由运行记录里的 `cost_micros` 换算（USD = micros / 1,000,000），本表不套用自估单价；配额阻塞的运行不计入均值。live 与 calibration 必须分表复算。
