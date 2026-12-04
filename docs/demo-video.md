# 演示录屏管道与本次实跑记录

日期：2026-12-04｜状态：管道已跑通，正片与竖版已由本次真实录制素材装配｜证据目录：`docs/evidence/raw/demo-video/20261204-063628-575732/`

目标：在终端里真实跑一遍五个常规镜头 + 一次外部 SIGKILL，事件逐条上屏，录制真实屏幕画面，再按片段装配正片与竖版；所有数字、哈希、时长都来自本次运行。补时长只复用同一次 run 的实拍片段、证据卡片与 transcript 回放（画面标注 `replay · run <id>`），不慢放、不定格、不做空镜，不跨 run 拼接。

## 一、本次实跑结论

| 项 | 值 |
| --- | --- |
| run_id | `20261204-063628-575732` |
| 代码基线 | 评测基线 commit `0f75425`（全码 `0f7542573bac3d47e1ed5bf122db3dc2ba9ca79e`）；capture 时刻工作树干净，manifest 记 `dirty=false`，`recorded_at_commit=0f75425` |
| 运行模式 | `capture`（真实屏幕录制） |
| 运行起止 | 2026-12-04 14:36:28 → 14:37:01（+08:00），elapsed 32.919s |
| 监听事件数 | 109（manifest `events.total_watched`） |
| 哈希校验 | `all_hash_consistent = true` |
| 正片（full） | `feature-full.mp4`，1920×1080，212.80s，h264 + AAC 44.1kHz 单声道；旁白为免费 AI 语音（Edge TTS，`zh-CN-YunyangNeural`，非真人录音），字幕已烧录，附 srt/ass，`duration_met=true`；无声母版 `feature-full-silent.mp4` 一并保留 |
| 竖版（full） | `vertical-full.mp4`，1080×1920，61.20s，h264 + AAC 44.1kHz 单声道，同款 Edge TTS AI 旁白与烧录字幕，附 srt/ass；`layout=reflowed`（fit-width 上下留背景，不做中心裁切），`duration_met=true` |
| 上传 / 外发 | 成片随仓库提交一并推送；证据原始片段不入库 |

> 正片目标区间 180–213s、竖版目标区间 55–65s，两条 full 片子均达标。补时长只复用本次 run 的实拍片段（已强模糊脱敏）+ 同 run transcript 回放 + 证据字段卡片；回放段画面右上角标注 `replay · run 20261204-063628-575732`，不会被当作第二次执行。原始短剪 `feature.mp4` / `vertical.mp4`（26.80s / 19.20s）仍保留在证据目录，未删除。
>
> 正片时长包含同 run 回放的静态停留；本次真实执行约 33s，实拍片段约 27s，回放段是同一 run transcript 的静态卡片停留，不是实时执行时长。

## 二、管道组成（`demo/recorder/`）

| 模块 | 职责 |
| --- | --- |
| `events.py` | `EventWatcher` 直连本地 PostgreSQL，按 `(task_id, event_seq)` 增量轮询，LISTEN/NOTIFY 唤醒兜底；逐条打印 seq、类型与关键字段（worker_id、tool、step、artifact_uri、sha256、model_calls、tool_calls、failure 码），结构化留痕为 `WatchedEvent`。表现层只读取事件，不构造、不回放。 |
| `pipeline.py` | 串行跑五个镜头 + `external_kill.run`，watcher 并发订阅；结束后汇总校验结论上屏，落 `transcript.log`、`five-shots.json`、`external-kill.json`。 |
| `capture.py` | 每个镜头起一路 ffmpeg avfoundation 真实屏幕录制；片段配 sidecar JSON（命令、起止、elapsed、真实时长与分辨率、sha256）。采集预热 1.0s、尾帧保留 0.8s，避免快镜头被首尾切掉。 |
| `render.py` | 按镜头顺序拼接：正片 scale + pad 到 1920×1080；竖版 fit-width 等比缩到宽度 1080、上下留深色背景（`layout=reflowed`，不做中心裁切）；字幕文案取自本次证据字段，SRT 按片段真实时长排版，libass 烧录。 |
| `assemble.py` | 在短剪基础上用同一次 run 素材装配 full 版本：片头卡（commit / 环境 / 复跑命令）、逐镜头标题卡、同 run transcript 逐条回放块（画面标 `replay · run <id>`）、结论卡；两阶段渲染——先把各段归一化成一条连续中间片，再在单条流上烧录 ASS 字幕；正片与竖版均叠加 Edge TTS 免费 AI 旁白（`zh-CN-YunyangNeural`），保留无声母版，竖版按 fit-width 重排（`layout=reflowed`）；manifest 逐段标注 `footage / title-card / replay / conclusion-card` 与来源行段，时长与音轨流以 ffmpeg 探测为准。 |
| `manifest.py` | 记录 commit（短码/全码/dirty）、run_id、时长、权限、校验结论、每任务 seq、证据与 transcript 哈希、视频条目、生成命令、素材来源。 |
| `permissions.py` | 只读探测屏幕录制 / 麦克风 / 终端自动化；屏幕录制是唯一开录必需项，其余两项不阻断、只告警。 |

镜头顺序（正片）：`normal → recovery → external-kill → cross-tenant → duplicate-effect → approval-gate`；竖版只取 `external-kill → recovery` 两段。

## 三、复跑命令

```bash
# 1. 授权只读探测（不弹窗、不绕过）
make check-demo-perms
# 等价：.venv/bin/python scripts/check_demo_permissions.py

# 2. dry-run：真实连库跑五镜头 + external-kill，事件上屏，落 transcript/manifest，不录屏幕
make demo-video-dryrun

# 3. 正式录制：终端里跑 capture，逐镜头录屏后装配正片与竖版
make demo-video
```

直接调用模块：

```bash
PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$(.venv/bin/python scripts/dev_db.py --url-only)" \
  .venv/bin/python -m demo.recorder --mode dry-run
PYTHONPATH=src:. AEGISLOOP_DATABASE_URL="$(.venv/bin/python scripts/dev_db.py --url-only)" \
  .venv/bin/python -m demo.recorder --mode capture
```

数据库为本地嵌入式 PostgreSQL（`scripts/dev_db.py`），无 Docker；demo worker 是本地确定性 worker，不烧真实模型额度。

## 四、本次实跑证据

### 4.1 镜头结论（来自 `five-shots.json` / `external-kill.json`）

| 镜头 | 实测字段 |
| --- | --- |
| normal | 事件 1–8；`model_calls=3`，`tool_calls=2`，`artifact_matches=true`，worker 退出码 0 |
| recovery | 第 4 条事件后崩溃；`reaped_attempts=2`；续写到第 8 条；`seqs_gap_free=true`；`state_hash_matches_reference=true`；归一化哈希 `ee9051726fbeffc1a556bdd9a1a74aa1ad3801aa7a1a7cde6b773eebb55c01a3` |
| cross-tenant | `owner_read=true`，`intruder_denied=2`，`unknown_uri_denied=true` |
| duplicate-effect | `attempt_count=1`，`responses_equal=true`，幂等键 `demo-dup-ea386168…` |
| approval-gate | `worker_exit=3`，`report_tool_calls=1`，`artifact_created=false` |
| external-kill | 外部信号 `SIGKILL`，`killed_returncode=-9`；`events_at_kill=4`；`reaped_attempts=1`；`final_events=8`；`seqs_gap_free=true`；`state_hash_matches_reference=true`；归一化哈希 `70860dff7483cf39676565c7eaf39d242442dc8ffcd2fe08118faab0baefb9c2` |

> `demo` 与 `external-kill` 是两次独立运行，各自有独立任务与参考哈希，两个归一化哈希不相等是正常的；每个文件内部自洽即可，不跨文件对比哈希。

### 4.2 片段与视频条目

原始片段分辨率 3456×2234（Retina 整屏采集），片段真实时长由 ffmpeg `-i` 解析，不靠 sidecar 估算：

| 片段 | 时长（s） | 字节 |
| --- | --- | --- |
| normal.mp4 | 2.00 | 316,834 |
| recovery.mp4 | 9.07 | 1,401,414 |
| external-kill.mp4 | 10.07 | 1,159,274 |
| cross-tenant.mp4 | 1.97 | 450,573 |
| duplicate-effect.mp4 | 1.50 | 426,419 |
| approval-gate.mp4 | 2.00 | 440,363 |

| 视频 | 画幅 | 时长 | 音轨 | 版式 | 达标 | sha256 |
| --- | --- | --- | --- | --- | --- | --- |
| feature-full.mp4 | 1920×1080 | 212.80s | AAC 44100Hz 单声道，Edge TTS AI 旁白 | fit-pad | true | `1d449cbbac876fe4fd05820a47e3c04061bd71b5c0a742d666ac71f143446fde` |
| feature-full-silent.mp4 | 1920×1080 | 212.80s | 无音轨（无声母版，供后期配音或替换音轨） | fit-pad | — | `cb405298fa1c99f14cddfd37d6e94f7808c2abf652be5ff560e79358b4b15aab` |
| vertical-full.mp4 | 1080×1920 | 61.20s | AAC 44100Hz 单声道，Edge TTS AI 旁白 | reflowed（fit-width，不裁切） | true | `fe7f80281b0494bceae0e74424e7fff3d3fb97c8a0b97db0dced7f29433d61b0` |
| feature.mp4（原始短剪，保留） | 1920×1080 | 26.80s | 无音轨 | — | — | `68e8993ad17f7ae4de9c5d08efb73cd9e51452b3026aab1dfe27b6cfc8a5b45f` |
| vertical.mp4（原始短剪，保留） | 1080×1920 | 19.20s | 无音轨 | — | — | `f3e1e8440cedd8a0da94c5fb39efc0b908c2370c4f98c85a54385e143f9b96c9` |

> 两条片子旁白均为免费 AI 语音（Edge TTS，`zh-CN-YunyangNeural`，非真人录音），稿见 `narration.md` 与 `narration-vertical.md`，每段对应一个时间区间；字幕已烧录，随包附 srt/ass。无声母版 `feature-full-silent.mp4` 供后期配音或替换音轨。竖版 `layout=reflowed`：终端画面等比缩到宽度 1080、上下留深色背景，回放长行主动换行，不做中心裁切。

### 4.2.1 full 版本分段构成（来源均为 run `20261204-063628-575732`）

正片 25 段、合计 212.79s（探测 212.80s）：

| 分段类型 | 段数 | 时长（s） | 来源 |
| --- | --- | --- | --- |
| 片头标题卡 | 1 | 12.0 | manifest：commit / elapsed / started_at / 复跑命令 |
| 镜头标题卡 | 6 | 30.0 | `five-shots.json` / `external-kill.json` 字段 |
| 实拍片段 footage | 6 | 26.79 | `footage/*.mp4` 本次真实录屏（装配前已强模糊脱敏） |
| transcript 回放 replay | 11 | 132.0 | `transcript.log` 指定行段，画面标 `replay · run …` |
| 结论卡 | 1 | 12.0 | 两个证据 JSON 的哈希与结论字段 |

竖版 8 段、合计 61.20s：片头卡 8.0s、镜头标题卡 2 段 10.0s、实拍 2 段 19.14s（external-kill + recovery）、回放 2 段 12.0s、结论卡 12.0s。

> 回放块的行段范围逐段写在 manifest `videos[].segments[].source`（如 `transcript.log 行 3–7`）；横幅中文行在回放画面里转成英文呈现，事件行原文不改写。装配命令：`.venv/bin/python -m demo.recorder.assemble --run-dir docs/evidence/raw/demo-video/20261204-063628-575732`。

### 4.3 证据文件哈希

| 文件 | sha256 | 字节 |
| --- | --- | --- |
| `five-shots.json` | `cfa0eaaa698e6a10527179bf8f6aaad7d521df7d682c35cffec1681658e3ec04` | 1514 |
| `external-kill.json` | `ff5594badecefe09b9cd091fb5f3a5c7fefdab89d2c4f4c64a6a7de62a6e9255` | 398 |
| `transcript.log` | `7835769fb298caed603c9053924d138031f4d6ccb6e44c7a1386da4d3a7f6c0c` | 12329 |

### 4.4 权限探测实测

| 权限 | 状态 | 说明 |
| --- | --- | --- |
| 屏幕录制 | authorized | `CGPreflightScreenCaptureAccess` 返回已授权；capture 门禁据此放行 |
| 麦克风 | not-determined | 尚未向系统请求过；未录真人音轨，旁白由 Edge TTS 在线合成 |
| 终端自动化 | unknown | TCC 数据库受系统保护不可读；管道本身不发 Apple Event，不阻断画面录制 |

## 五、已知限制与未做事项

1. **实拍时长有限，补时长靠同 run 卡片与回放**：本地确定性 demo 单次运行约 33 秒，实拍片段合计 26.79s，快镜头（normal、cross-tenant、duplicate、approval-gate）本身只有 1.5–2.5 秒。full 版本的补足部分全部来自同一次 run：证据字段卡片与 transcript 回放块，没有慢放、定格、重复播放或空镜；若以后引入第二次 run 对比，必须在画面与 manifest 并排标注两个 run_id，不剪成一次连续执行。
2. **旁白为免费 AI 语音**：真人麦克风未授权，正片与竖版旁白由 Edge TTS（`zh-CN-YunyangNeural`，无 key 在线合成）生成，不是真人录音；字幕文案已烧录，附 srt/ass。无声母版 `feature-full-silent.mp4` 供后期配音或替换音轨。
3. **竖版版式为 reflowed**：不再中心裁切，终端画面 fit-width 缩到宽度 1080、上下留背景，回放长行主动换行；artifact_uri、sha256、事件 seq 不被侧切。实拍终端本身字号较小，细节以正片与 transcript 为准。
4. **Dock 与菜单栏入镜**：整屏采集，底部 Dock 与菜单栏留在画面内；未隐藏。实拍屏幕区域已在装配前做强高斯模糊 + 压暗脱敏，成片只引用脱敏副本，保留片段仅作节奏与结构示意。
5. **前台终端重录未成功**：尝试通过 LaunchServices 在可见 Terminal 窗口内起录制进程，但终端未能切到最前，采集画面仍带入录制时刻的桌面其他窗口；原始含个人信息的片段只留在仓库 run 目录，未同步进交付包。
6. **捕获时工作区干净**：本次 run 在评测基线 `0f75425` 的干净工作树上录制，manifest 记 `dirty=false`；装配脚本改动不进入捕获环境。

## 六、真实性红线

- 视频必须是本次真实运行录下的片段；不同 run 的素材不能剪成一次连续执行，需要对比就并排并标两个 run_id。
- 缺片段、未授权或 ffmpeg 不可用时，渲染记 `skipped` 并写原因；不生成占位画面，不用截图/合成画面替代录制。
- 未跑过的时长、分辨率、指标一律留空或标 `skipped`，不预填模板数字。
- 字幕数字全部取自本次证据 JSON；改字幕前先核对证据文件，数字与预期不符时以实际输出为准，必要时重跑。
- 未取得屏幕录制授权时 capture 模式直接拒绝开录，不绕过系统弹窗。

## 七、测试与静态检查

- 新增录屏子包单元测试 8 项、dry-run 端到端集成测试 1 项；全量 `pytest`：591 passed、1 skipped（共 592 项，2026-12-04，`AEGISLOOP_TEST_DATABASE_URL` 指向本地嵌入式 PostgreSQL）。
- 本次新增文件 `ruff check` / `ruff format` 干净；`benchmark/` 下既有告警属另一条在途线，不在本次范围内。
