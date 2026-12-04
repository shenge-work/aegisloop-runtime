# 竖版 AI 语音旁白稿（mode=ai_free_tts）

- run_id：`20261204-063628-575732`
- 提供方：edge-tts（微软 Edge 在线 TTS，免费无 key）
- 音色：YunyangNeural (zh-CN, 男声 · 专业播报)（`zh-CN-YunyangNeural`）
- 语速：+0%；采样率：44100 Hz，声道：1（单声道）
- 性质：**免费 AI 语音合成，不是真人录音**；字幕已烧录并随包附 srt/ass。
- 内容约束：旁白只陈述本次证据字段，未引入未跑过的数字。

| # | 时间区间 | 镜头 | 旁白稿 | 证据来源 | 音频时长(s) |
| --- | --- | --- | --- | --- | --- |
| 1 | 0.00–8.00 | 片头 | 这是 AegisLoop 故障恢复演示：进程被杀后由续跑链路恢复。 | manifest（run_id / commit / elapsed） | 5.45 |
| 2 | 8.00–29.10 | external-kill | 任务被外部 SIGKILL，返回码负九，事件停在第四条。租约过期后 reaper 接管，续跑到第八条，序号无空洞。 | external-kill.json | 9.77 |
| 3 | 29.10–49.20 | recovery | 第二个镜头模拟崩溃，第四条事件后中断，续写至第八条，序号无空洞，状态哈希和参考一致。 | five-shots.json · recovery | 8.33 |
| 4 | 49.20–61.20 | 结论 | 两条恢复线都回到第八条，序号无空洞，状态哈希与参考一致。 | five-shots.json / external-kill.json | 5.98 |
