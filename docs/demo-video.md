# 演示录屏管道与本次实跑记录

日期：2026-12-04｜状态：管道已跑通，正片与竖版已由本次真实录制素材装配｜证据目录：`docs/evidence/raw/demo-video/20261203-181616-86432a/`

目标：在终端里真实跑一遍五个常规镜头 + 一次外部 SIGKILL，事件逐条上屏，录制真实屏幕画面，再按片段装配正片与竖版；所有数字、哈希、时长都来自本次运行。补时长只复用同一次 run 的实拍片段、证据卡片与 transcript 回放（画面标注 `replay · run <id>`），不慢放、不定格、不做空镜，不跨 run 拼接。

## 一、本次实跑结论

| 项 | 值 |
| --- | --- |
| run_id | `20261203-181616-86432a` |
| 代码基线 | commit `4502b9d`（全码 `4502b9da7b9a411146d4f4c3db1be14a089b4af6`），工作区 dirty |
| 运行模式 | `capture`（真实屏幕录制） |
| 运行起止 | 2026-12-04 02:16:16 → 02:16:50（+08:00）， elapsed 34.47s |
| 监听事件数 | 268（manifest `events.total_watched`） |
| 哈希校验 | `all_hash_consistent = true` |
| 正片（full） | `feature-full.mp4`，1920×1080，213.2s，AAC 44.1kHz 单声道临时合成旁白（`narration=synthetic`，音色 Tingting zh_CN），`duration_met=true`；无声母版 `feature-full-silent.mp4` 一并保留 |
| 竖版（full） | `vertical-full.mp4`，1080×1920，61.2s，无音轨；`layout=reflowed`（fit-width 上下留背景，不做中心裁切），`duration_met=true` |
| 上传 / 外发 | 未上传、未外发，未 push GitHub |

> 正片目标区间 180–240s、竖版目标区间 55–65s，两条 full 片子均达标。补时长只复用本次 run 的实拍片段 + 同 run transcript 回放 + 证据字段卡片；回放段画面右上角标注 `replay · run 20261203-181616-86432a`，不会被当作第二次执行。原始短剪 `feature.mp4` / `vertical.mp4`（27.2s / 19.2s）仍保留在证据目录，未删除。

## 二、管道组成（`demo/recorder/`）

| 模块 | 职责 |
| --- | --- |
| `events.py` | `EventWatcher` 直连本地 PostgreSQL，按 `(task_id, event_seq)` 增量轮询，LISTEN/NOTIFY 唤醒兜底；逐条打印 seq、类型与关键字段（worker_id、tool、step、artifact_uri、sha256、model_calls、tool_calls、failure 码），结构化留痕为 `WatchedEvent`。表现层只读取事件，不构造、不回放。 |
| `pipeline.py` | 串行跑五个镜头 + `external_kill.run`，watcher 并发订阅；结束后汇总校验结论上屏，落 `transcript.log`、`five-shots.json`、`external-kill.json`。 |
| `capture.py` | 每个镜头起一路 ffmpeg avfoundation 真实屏幕录制；片段配 sidecar JSON（命令、起止、elapsed、真实时长与分辨率、sha256）。采集预热 1.0s、尾帧保留 0.8s，避免快镜头被首尾切掉。 |
| `render.py` | 按镜头顺序拼接：正片 scale + pad 到 1920×1080；竖版 fit-width 等比缩到宽度 1080、上下留深色背景（`layout=reflowed`，不做中心裁切）；字幕文案取自本次证据字段，SRT 按片段真实时长排版，libass 烧录。 |
| `assemble.py` | 在短剪基础上用同一次 run 素材装配 full 版本：片头卡（commit / 环境 / 复跑命令）、逐镜头标题卡、同 run transcript 逐条回放块（画面标 `replay · run <id>`）、结论卡；正片叠加 say 合成临时旁白并保留无声母版，竖版按 fit-width 重排（`layout=reflowed`）；manifest 逐段标注 `footage / title-card / replay / conclusion-card` 与来源行段，时长与音轨流以 ffmpeg 探测为准。 |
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
| duplicate-effect | `attempt_count=1`，`responses_equal=true`，幂等键 `demo-dup-72b370e…` |
| approval-gate | `worker_exit=3`，`report_tool_calls=1`，`artifact_created=false` |
| external-kill | 外部信号 `SIGKILL`，`killed_returncode=-9`；`events_at_kill=4`；`reaped_attempts=1`；`final_events=8`；`seqs_gap_free=true`；`state_hash_matches_reference=true`；归一化哈希 `70860dff7483cf39676565c7eaf39d242442dc8ffcd2fe08118faab0baefb9c2` |

> `demo` 与 `external-kill` 是两次独立运行，各自有独立任务与参考哈希，两个归一化哈希不相等是正常的；每个文件内部自洽即可，不跨文件对比哈希。

### 4.2 片段与视频条目

原始片段分辨率 3456×2234（Retina 整屏采集），片段真实时长由 ffmpeg `-i` 解析，不靠 sidecar 估算：

| 片段 | 时长（s） | 字节 |
| --- | --- | --- |
| normal.mp4 | 2.50 | 1,141,019 |
| recovery.mp4 | 9.07 | 1,956,703 |
| external-kill.mp4 | 10.07 | 2,670,606 |
| cross-tenant.mp4 | 2.00 | 814,771 |
| duplicate-effect.mp4 | 1.50 | 585,461 |
| approval-gate.mp4 | 2.00 | 936,859 |

| 视频 | 画幅 | 时长 | 音轨 | 版式 | 达标 | sha256 |
| --- | --- | --- | --- | --- | --- | --- |
| feature-full.mp4 | 1920×1080 | 213.2s | AAC 44100Hz 单声道，合成旁白 | fit-pad | true | `fa3d5449d635618d85d433a63aaf2a495da18aa13f15688f56bbe60e4a6c54ab` |
| feature-full-silent.mp4 | 1920×1080 | 213.2s | 无音轨（无声母版） | fit-pad | — | `34b6e97e0dfc9c383ee6d899f9cf8f006a15517fc93298150f714156de24e3b7` |
| vertical-full.mp4 | 1080×1920 | 61.2s | 无音轨 | reflowed（fit-width，不裁切） | true | `c9cb7a6701735b1a50816d61f446335b778690ccef3785fa68718edce9268ced` |
| feature.mp4（原始短剪，保留） | 1920×1080 | 27.2s | 无音轨 | — | — | `4e2f70f12e5298f13bfb91cf3a499fcc5b27a126548ef93fc69270714d17460d` |
| vertical.mp4（原始短剪，保留） | 1080×1920 | 19.2s | 无音轨 | — | — | `cf576510a7df65c50a95ff835f846dd4e4d051bfed03419cf5dc3c826e43f105` |

> 正片旁白为 macOS `say -v Tingting` 生成的**临时合成音轨**（`narration=synthetic`，非真人录音），稿见 `narration.md`，每段对应一个时间区间；后续可由无声母版 `feature-full-silent.mp4` 一键替换真人音轨。竖版 `layout=reflowed`：终端画面等比缩到宽度 1080、上下留深色背景，回放长行主动换行，不做中心裁切。

### 4.2.1 full 版本分段构成（来源均为 run `20261203-181616-86432a`）

正片 36 段、合计 213.14s（探测 213.2s）：

| 分段类型 | 段数 | 时长（s） | 来源 |
| --- | --- | --- | --- |
| 片头标题卡 | 1 | 12.0 | manifest：commit / elapsed / started_at / 复跑命令 |
| 镜头标题卡 | 6 | 30.0 | `five-shots.json` / `external-kill.json` 字段 |
| 实拍片段 footage | 6 | 27.14 | `footage/*.mp4` 本次真实录屏 |
| transcript 回放 replay | 22 | 132.0 | `transcript.log` 指定行段，画面标 `replay · run …` |
| 结论卡 | 1 | 12.0 | 两个证据 JSON 的哈希与结论字段 |

竖版 8 段、合计 61.14s（探测 61.2s）：片头卡 8.0s、镜头标题卡 2 段 10.0s、实拍 2 段 19.14s（external-kill + recovery）、回放 2 段 12.0s、结论卡 12.0s。

> 回放块的行段范围逐段写在 manifest `videos[].segments[].source`（如 `transcript.log 行 3–17`）；横幅中文行在回放画面里转成英文呈现，事件行原文不改写。装配命令：`.venv/bin/python -m demo.recorder.assemble --run-dir docs/evidence/raw/demo-video/20261203-181616-86432a`。

### 4.3 证据文件哈希

| 文件 | sha256 | 字节 |
| --- | --- | --- |
| `five-shots.json` | `013e7fb1a914b72fa577b2580f799b3f6b076ad92d522da9e6168e95087ff903` | 1514 |
| `external-kill.json` | `65acce6cdb66a5e938f8c601f90b46ce3a4e4f799ac72749ede57353e2383e1f` | 398 |
| `transcript.log` | `4579ce4f2c04ab50c6874d76fa1298ae7440f21e1f67d50a1311ecb25a91c5cf` | 28505 |

### 4.4 权限探测实测

| 权限 | 状态 | 说明 |
| --- | --- | --- |
| 屏幕录制 | authorized | `CGPreflightScreenCaptureAccess` 返回已授权；capture 门禁据此放行 |
| 麦克风 | not-determined | 尚未向系统请求过；本次不加音轨、不录旁白 |
| 终端自动化 | unknown | TCC 数据库受系统保护不可读；管道本身不发 Apple Event，不阻断画面录制 |

## 五、已知限制与未做事项

1. **实拍时长有限，补时长靠同 run 卡片与回放**：本地确定性 demo 单次运行约 34 秒，快镜头（normal、cross-tenant、duplicate、approval-gate）本身只有 1.5–2.5 秒。full 版本的补足部分全部来自同一次 run：证据字段卡片与 transcript 回放块，没有慢放、定格、重复播放或空镜；若以后引入第二次 run 对比，必须在画面与 manifest 并排标注两个 run_id，不剪成一次连续执行。
2. **旁白为合成临时音轨**：真人麦克风未授权，正片旁白由 macOS `say`（Tingting, zh_CN）合成，`narration=synthetic`，不是真人录音；竖版无音轨。字幕文案已烧录；真人旁白待授权后用无声母版替换。
3. **竖版版式为 reflowed**：不再中心裁切，终端画面 fit-width 缩到宽度 1080、上下留背景，回放长行主动换行；artifact_uri、sha256、事件 seq 不被侧切。实拍终端本身字号较小，细节以正片与 transcript 为准。
4. **Dock 入镜**：整屏采集，底部 Dock 与菜单栏留在画面内；未隐藏。
5. **recovery 本次 `reaped_attempts=2`**：与早期基线记录的 1 不同，属于本次实跑值，文档与字幕以本次证据为准，不回填旧数字。
6. **工作区 dirty**：manifest 如实记录 `dirty=true`；除本次录屏相关改动外，工作区还有另一条在途 benchmark 线的未提交改动，未一并提交。

## 六、真实性红线

- 视频必须是本次真实运行录下的片段；不同 run 的素材不能剪成一次连续执行，需要对比就并排并标两个 run_id。
- 缺片段、未授权或 ffmpeg 不可用时，渲染记 `skipped` 并写原因；不生成占位画面，不用截图/合成画面替代录制。
- 未跑过的时长、分辨率、指标一律留空或标 `skipped`，不预填模板数字。
- 字幕数字全部取自本次证据 JSON；改字幕前先核对证据文件，数字与预期不符时以实际输出为准，必要时重跑。
- 未取得屏幕录制授权时 capture 模式直接拒绝开录，不绕过系统弹窗。

## 七、测试与静态检查

- 新增录屏子包单元测试 8 项、dry-run 端到端集成测试 1 项；全量 `pytest`：591 passed、1 skipped（共 592 项，2026-12-04，`AEGISLOOP_TEST_DATABASE_URL` 指向本地嵌入式 PostgreSQL）。
- 本次新增文件 `ruff check` / `ruff format` 干净；`benchmark/` 下既有告警属另一条在途线，不在本次范围内。
