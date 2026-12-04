# 项目文档导航

## 开发时按此顺序阅读

1. [technical-plan.md](technical-plan.md)：唯一技术方案母本，定义领域语义、接口、边界和最终验收。
2. [runtime-kernel-redesign.md](runtime-kernel-redesign.md)：五大职责对照、差距证据与 K1–K3 内核校准方案。
3. [execution-playbook.md](execution-playbook.md)：当前要做什么、怎么做、如何验证、交付什么证据。
4. [environment.md](environment.md)：环境版本、安装步骤、启动和自检命令。
5. [verification-log.md](verification-log.md)：真实执行结果；没有证据不得把阶段标为 VERIFIED。
6. [architecture.md](architecture.md)：核心不变量速查，不替代完整技术方案。
7. [demo.md](demo.md)：五个端到端镜头与复跑命令。
8. [soak.md](soak.md)：长稳注入、公开扫描与全新环境复跑。
9. [roadmap.md](roadmap.md)：阶段状态和下一次动作摘要。
10. [p0-hardening.md](p0-hardening.md)：P0 加固清单，按工作包列出改动、表、测试与验收命令。
11. [reference-open-go-work.md](reference-open-go-work.md)：第三方参照（数字员工平台）的吸收清单，含来源事实、许可证红线、O-1～O-8 的落地状态与逐项验收。
12. [benchmark-agent-audit.md](benchmark-agent-audit.md)：真实模型 agent loop 的审计与评分口径问题清单，属评测侧参考。
13. [iteration-plan.md](iteration-plan.md)：下一轮迭代的优先级、工作量与验收口径；改代码前先看这里排期。
14. [evidence-publishing.md](evidence-publishing.md)：测试与测评怎么采、怎么存、怎么上个人站；含一次性数据库复跑配方与诚实性红线。
15. [frontend-main-flow.md](frontend-main-flow.md)：前端现状诊断、六屏信息架构与"一条任务跑完"的验收清单。
16. [demo-video.md](demo-video.md)：演示视频的分镜、旁白、录制与后期规范。
17. [benchmark-relay.md](benchmark-relay.md)：评测走哪个渠道；百炼为默认、魔搭只冒烟、中转站分类与成本口径。

## 架构决策

- [ADR-0001](adr/0001-event-sourced-runtime.md)：事件溯源、租约、幂等副作用。
- [ADR-0002](adr/0002-evaluation-platform.md)：Braintrust 主选、全自托管备选。
- [ADR-0003](adr/0003-ecosystem-adoption.md)：生态吸收边界，采纳 / 条件采纳 / 拒绝清单与反转条件。
- [ADR-0004](adr/0004-rbac-lite.md)：RBAC-lite 角色、动作矩阵、判定顺序与授权审计。
- [ADR-0005](adr/0005-deepeval-grader.md)：DeepEval 只作评分指标库，judge 钉版本、数据集固定、评分与运行时隔离。
- [ADR-0006](adr/0006-memory-recall.md)：记忆召回钉版事件，`MEMORY_RECALLED` 只记账、不进状态，重放不重查库。

## 文档同步规则

- 技术语义变化：更新 technical-plan，并新增或更新 ADR。
- 执行顺序或验收变化：同步 execution-playbook 和 roadmap。
- 每次测试：追加 verification-log；原始输出放 evidence/，不要只写“通过”。
- 环境版本变化：更新 environment 和对应 ENV 记录。
- README 只保留快速开始和能力边界，详细内容通过相对链接跳转。

## 私有参考与公开方案

项目只记录通用 Runtime 的自主设计。私有业务项目可作为兼容性、工作负载和故障样本参考，但其源码、客户字段、品牌、内部地址和业务 Prompt 不进入本仓库。
