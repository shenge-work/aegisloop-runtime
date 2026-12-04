# 正片 AI 语音旁白稿（mode=ai_free_tts）

- run_id：`20261204-063628-575732`
- 提供方：edge-tts（微软 Edge 在线 TTS，免费无 key）
- 音色：YunyangNeural (zh-CN, 男声 · 专业播报)（`zh-CN-YunyangNeural`）
- 语速：+0%；采样率：44100 Hz，声道：1（单声道）
- 性质：**免费 AI 语音合成，不是真人录音**；字幕已烧录并随包附 srt/ass。
- 内容约束：旁白只陈述本次证据字段，未引入未跑过的数字。

| # | 时间区间 | 镜头 | 旁白稿 | 证据来源 | 音频时长(s) |
| --- | --- | --- | --- | --- | --- |
| 1 | 0.00–12.00 | 片头 | 本次为演示录制，提交 0f75425，运行 32.919 秒，含同 run 事件回放。 | manifest（run_id / commit / elapsed） | 7.85 |
| 2 | 12.00–43.03 | normal | 第一个镜头是正常任务。事件一到八，模型调用 3 次，工具调用 2 次，产物校验一致。 | five-shots.json · normal | 8.04 |
| 3 | 43.03–81.13 | recovery | 第二个镜头模拟崩溃。任务在第 4 条事件后中断，续写到第 8 条，序号没有空洞，状态哈希和参考一致。 | five-shots.json · recovery | 9.5 |
| 4 | 81.13–120.23 | external-kill | 第三个镜头从外部直接 SIGKILL，返回码 -9，事件停在第 4 条。租约过期后 reaper 接管，续写到第 8 条，序号无空洞，哈希一致。 | external-kill.json | 11.81 |
| 5 | 120.23–151.23 | cross-tenant | 第四个镜头验证跨租户隔离。换租户读取产物，两次越权都被拒绝。 | five-shots.json · cross-tenant | 6.82 |
| 6 | 151.23–169.76 | duplicate-effect | 第五个镜头验证幂等。同一幂等键重复投递，只产生一次尝试，两次响应相同。 | five-shots.json · duplicate-effect | 7.7 |
| 7 | 169.76–200.79 | approval-gate | 第六个镜头是审批门。未获批准时产物不存在，worker 以退出码三退出。 | five-shots.json · approval-gate | 6.91 |
| 8 | 200.79–212.79 | 结论 | 最后核对：正常产物一致，两条恢复线都从第四条到第八条，序号无空洞，哈希一致。 | five-shots.json / external-kill.json | 7.97 |
