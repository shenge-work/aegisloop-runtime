# 项目文档导航

## 开发时按此顺序阅读

1. [technical-plan.md](technical-plan.md)：唯一技术方案母本，定义领域语义、接口、边界和最终验收。
2. [execution-playbook.md](execution-playbook.md)：当前要做什么、怎么做、如何验证、交付什么证据。
3. [environment.md](environment.md)：环境版本、安装步骤、启动和自检命令。
4. [verification-log.md](verification-log.md)：真实执行结果；没有证据不得把阶段标为 VERIFIED。
5. [architecture.md](architecture.md)：核心不变量速查，不替代完整技术方案。
6. [demo.md](demo.md)：五个端到端镜头与复跑命令。
7. [soak.md](soak.md)：长稳注入、公开扫描与全新环境复跑。
8. [roadmap.md](roadmap.md)：阶段状态和下一次动作摘要。

## 架构决策

- [ADR-0001](adr/0001-event-sourced-runtime.md)：事件溯源、租约、幂等副作用。
- [ADR-0002](adr/0002-evaluation-platform.md)：Braintrust 主选、全自托管备选。

## 文档同步规则

- 技术语义变化：更新 technical-plan，并新增或更新 ADR。
- 执行顺序或验收变化：同步 execution-playbook 和 roadmap。
- 每次测试：追加 verification-log；原始输出放 evidence/，不要只写“通过”。
- 环境版本变化：更新 environment 和对应 ENV 记录。
- README 只保留快速开始和能力边界，详细内容通过相对链接跳转。

## 私有参考与公开方案

项目只记录通用 Runtime 的自主设计。私有业务项目可作为兼容性、工作负载和故障样本参考，但其源码、客户字段、品牌、内部地址和业务 Prompt 不进入本仓库。
