# ComfyModelManager · ComfyUI 模型迁移管家

可视化工具：把「模型迁移（体检→规划→执行→配置→验证→回滚）、模型分层（热冷调优 / SSD 共享池）、多实例管理（总启动器 / 节点注册表 / 工作流库）」全流程图形化。基于 Python 标准库 + 浏览器，**零第三方依赖**。

**版本 v1.0.0** · 文档入口：
- 快速上手 / 日常操作 → [USER_GUIDE.md](USER_GUIDE.md)
- 设计思想 / 开发过程 / 技术决策 → [DESIGN_AND_DEVELOPMENT.md](DESIGN_AND_DEVELOPMENT.md)、[SMART_GUIDE.md](SMART_GUIDE.md)
- 多实例架构讨论 → [ARCHITECTURE.md](ARCHITECTURE.md)

## 启动

双击 `run.bat`（或 `python server.py`），浏览器自动打开 `http://127.0.0.1:8770`。

- 优先使用系统 `python`；没有则回退到 `D:\Ai\ComfyUI_windows_portable\python_embeded\python.exe`。
- `mklink /J`、`robocopy` **不需要管理员权限**。
- 停止服务：在窗口按 Ctrl+C。

## 功能

页签按五大类组织，导航用 **A–E 大类码 + 组内序号** 标识（蓝/绿/橙/紫/灰分色），与原 ⓪–⑭ 历史编号一一对应、不再混淆：

| 分组 | 页签（新编号 = 原编号） |
|---|---|
| A · 全局（蓝） | A1 初始化（原⓪）、A2 查看日志（原⑨） |
| B · 模型迁移（绿，v1.0 流水线，按 B1→B6 顺序走；B7 看状态） | B1 体检（原①）、B2 规划（原②）、B3 执行（原③）、B4 配置（原④）、B5 验证（原⑤）、B6 回滚（原⑥）、B7 迁移状态（原⑩） |
| C · 模型分层（橙，E 全量库 ↔ D 池热点） | C1 热冷调优（原⑦）、C2 SSD 共享池（原⑭） |
| D · 多实例（紫，v1.1 日常主战场） | D1 总启动器（原⑪）、D2 节点注册表（原⑫）、D3 工作流库（原⑬） |
| E · 旧版（灰） | E1 节点快照（旧，原⑧；功能保留但弱化——节点管理请用 D2） |

> 下表及 ARCHITECTURE.md 仍沿用历史 ⓪–⑭ 编号，与导航新编号按上表对应。

| 步骤 | 功能 |
|---|---|
| ① 体检 | 扫描安装目录：磁盘容量/SSD-HDD 类型、模型目录大小、已有联接、yaml 状态、占用进程/端口 |
| ② 规划 | **双模式**：A 手动勾选目录（原方式，实时校验空间/冲突/HDD 风险、预览命令）；B 按常用工作流保留——扫描工作流 JSON，解析其模型依赖，把常用模型留在 SSD（存到 `models/_workflow_keep/`），其余迁移，并自动写 D 端 yaml |
| ③ 执行 | 二次确认后迁移，封装 `robocopy /MOVE /XJ /MT`，SSE 实时进度与日志 |
| ④ 配置 | 生成 `extra_model_paths.yaml`、自定义目录联接、多实例启动 `.bat`（端口隔离） |
| ⑤ 验证 | 检查链接目标、目录一致性、空间释放 |
| ⑥ 回滚 | 依据 `manifest.json` 反向迁移、删链接，撤销最近一次迁移 |
| ⑦ 热冷调优 | **单文件回热**：只把选中的模型复制到本地 `_hot` 文件夹，并自动给 D 端写 yaml，其余模型仍从 E 盘可见；可「撤销回热」还原。自定义目录（yaml 管不到）才整目录复制 |
| ⓪ 初始化 | 「⓪ 初始化」标签页：一次性配置全部预设——实例父目录（默认 `D:\Ai\00-ComfyUI-Instance`）、克隆源、共享仓库、端口范围、全局下载/API 代理、SSD 共享池目录 / 升温来源仓库 / 容量上限（阶段 4）。保存于 `state/config.json` 的 `setup` 键，新建实例等后续功能都读取这里；改父目录只影响之后新建的实例，不动已建实例 |
| ⑧ 节点快照（旧版） | 旧版「E1 节点快照（原⑧）」标签页：仅导出/恢复节点名 + git 地址（恢复时只 git pull，不装缺失节点、不记版本/commit），导航中已归入「E · 旧版」并弱化。**节点管理请优先用 D2 节点注册表** |
| ⑫ 节点注册表 | 「⑫ 节点注册表」标签页：扫描各实例 / 资产源 -old 的 custom_nodes，登记 git 地址、版本 / commit、requirements 依赖清单、0.47.0 兼容性验证状态；跨实例对比重复 / 独有节点；贴入依赖清单预判冲突（冲突即"派生新实例"的触发依据）。纯只读，不自动安装升级。**定位**：它是长期的节点资产账本 + 冲突预警器，不是旧节点临时清单——扫描源含 -old 与所有已注册实例，数据存 `state/nodes.json`，-old 删掉后账本与预警照常可用（详见 `ARCHITECTURE.md` §6.2.1） |
| ⑬ 工作流库 | 「⑬ 工作流库」标签页：扫描各来源（资产源 -old + 已注册实例）的工作流，按场景自动归类（H3视频 / Qwen图像 / TTS语音 / 音乐 / 杂项，可手动改），提取每个工作流引用的模型与节点包依赖、sha256；支持逐工作流快照 / 回滚、按场景打包导出 zip 并导入到目标实例（按场景迁移工作流）。目录存 `state/workflows_lib.json`，快照存 `state/workflow_snapshots/` |
| ⑭ SSD 共享池 | 「⑭ SSD 共享池」标签页：跨实例热点模型缓存。从 E 仓库按需 `copy2` 升温到 SSD 池（不删 E 源），列出池中模型可卸载；把池挂载到指定实例（yaml 末尾追加 `ssd_pool` 段、排在 shared_repo 之后使 SSD 优先命中），可卸载挂载。硬上限 150 GB（「⓪ 初始化」可改）。池目录默认 `D:\AIStore\ComfyModels`，清单存 `state/ssd_pool.json`。**当前池已落地 112.86 GB（`-old` 的 `_workflow_keep` 同卷移入，占 75.2%）** |
| ⑨ 查看日志 | 「⑨ 查看日志」标签页：查看全部日志或按任务查看，支持关键词过滤、控制显示行数（500/2000/5000/全部） |
| ⑩ 迁移状态 | 「⑩ 迁移状态」标签页：只读列出每个顶层目录是否已迁移（junction → 仓库）、目标位置与体积；点目录名看其中文件明细。无需敲命令即可确认某个目录/文件迁没迁 |
| ⑪ 总启动器 | 「⑪ 总启动器」标签页：统一管理多套实例——按场景新建（克隆 0.47.0，`site-packages` 用 NTFS 硬链接共享，**物理占用约 0.17 GB/实例**，逻辑显示 5.5 GB 但不重复占盘），实例创建在「⓪ 初始化」配置的实例父目录下（默认 `<父目录>\ComfyUI-<场景>`，父目录默认 `D:\Ai\00-ComfyUI-Instance`）、端口自动分配（默认 8188–8200，可在初始化改）、启停/PID 状态、代理配置（全局默认 + 每实例覆盖，分下载/API 两类）、**从基准目录升级实例**（先预览变更再执行，自定义节点/模型/工作流保留，替换前备份到 `.upgrade/<时间>`，可回滚）。实例注册表 `state/instances.json`，首启自动登记当前新装为默认实例。基准实例 `inst-default`（8188）启动/重启有二次确认（基准目录不应日常使用） |

### ⑬ 工作流库 ·「操作」列按钮说明

工作流清单每行右侧「操作」列有三个按钮，作用与安全性如下：

| 按钮 | 对应接口 | 做什么 | 是否改动文件 |
|---|---|---|---|
| **快照** | `POST /api/workflow-lib/snapshot` | 把该工作流的 JSON **原文件**复制一份到 `state/workflow_snapshots/<工作流ID>/<时间戳>.json`，并在目录里登记一份快照记录（含 sha256）。可反复执行，每次生成带时间戳的新快照，编号从 1 递增。 | **只读源文件**，仅在 `state/` 下新增快照副本，不动原工作流。 |
| **解析模型** | `POST /api/workflow-lib/resolve-models` | 弹窗让你填一个模型目录绝对路径（默认 `D:\Ai\ComfyUI_windows_portable\ComfyUI\models`）。工具按文件名在该目录（含子目录）里查找此工作流引用的每个模型，结果以提示框显示「命中 X 个 / 缺失 Y 个」，缺失的会列出文件名。用于确认这个工作流搬到新实例后，模型是否齐全。 | **纯只读**，不写任何文件。 |
| **回滚** | `GET /api/workflow-lib/snapshots?id=` + `POST /api/workflow-lib/restore` | 先列出该工作流已有的全部快照（序号 + 时间 + sha256），输入序号后，把所选快照**覆盖写回工作流的原始路径**，并更新目录里的 sha256。 | ⚠ **会覆盖原工作流文件**（写回 `path` 指向的源文件）。执行前务必确认选对了快照。 |

补充要点：

- **顺序建议**：想保留还原点，先点「快照」，以后才能「回滚」到这一份。**没有任何快照时点「回滚」会提示「该工作流还没有快照」**，不会执行。
- **场景下拉框**（「场景」列，不在操作列）：切换后把该工作流归类到 H3视频 / Qwen图像 / TTS语音 / 音乐 / 杂项，仅改 `state/workflows_lib.json` 里的标记（`scene_override=true`），不动原文件；「按场景打包导出」用的就是这个归类。
- **快照与回滚都限定在这一条工作流**：按工作流 ID 隔离，不会波及其他工作流。快照文件存在 `state/workflow_snapshots/`，即使原工作流从磁盘删除，快照副本仍在（但「回滚」需要源文件路径仍存在才能写回）。
- 清单里的「模型依赖 N 个 / 节点包 M 个」是扫描时从 JSON 静态提取的引用，**可能包含运行时下拉选择、API 传参这类 JSON 里没写死的文件名**；「解析模型」是拿这份清单去实际目录核对，两者结合使用。

## 安全设计

- 所有破坏性操作（迁移/回滚/回热/配置）均**二次确认**。
- 路径白名单：只接受 models 下已知目录名；拒绝系统目录/根目录。
- 占用检测：迁移前检测 ComfyUI 进程。
- `robocopy /XJ` 不跟随已有联接，避免循环复制。
- `manifest.json`（`state/manifests/`）记录每次迁移的操作，用于回滚与审计。
- 全程日志：`logs/app.log`，每个任务另有 `state/jobs/<id>.log`。

## 目录结构

```
ComfyModelManager/
  run.bat             启动脚本
  server.py           HTTP 服务 + API
  core/
    common.py         路径安全/subprocess/日志/manifest
    jobs.py           任务线程 + 事件总线
    scanner.py        环境探测
    planner.py        空间/冲突校验 + 命令预览
    executor.py       迁移/配置/验证/回滚/热冷调优/工作流保留
    workflow.py       工作流扫描 + 模型依赖解析
    planner.py        手动规划 + 工作流保留规划
    snapshot.py       节点快照
  web/                index.html / app.js / style.css
  state/              config / manifest / jobs / reports
  logs/               运行日志
```

## 典型流程（对应本次场景）

1. ① 体检：扫描 `D:\Ai\ComfyUI_windows_portable`，确认 D 盘 SSD 将满、E 盘 HDD 宽松。
2. ② 规划：源 `D:\...\ComfyUI\models`，仓库 `E:\AIStore\ComfyModels`，勾选全部非空目录，勾选「并入已有模型」并填 E 旧安装 models 路径。
3. ③ 执行：确认迁移。
4. ④ 配置：为 E 盘实例生成 yaml + 联接 + `run-port-8189.bat`。
5. ⑤ 验证：确认所有链接正常。
6. ⑦ 若加载变慢：把高频大模型（如 H3）回热到 D 盘 SSD。

### 工作流保留模式（规划页模式 B）

适合"某个常用工作流的相关模型要留在 SSD"的场景，一次规划到位，不必事后回热：

1. ② 规划 → 切到「B · 按工作流保留」，填 ComfyUI 根目录，点「扫描工作流」。
2. 勾选常用工作流（默认勾选 `use` 组），点「生成保留方案」。
3. 工具解析每个工作流引用的模型（文件名 + 绝对路径），映射到磁盘实际文件，列出"保留 X GB / 迁移 Y GB"。
4. ③ 执行：保留文件复制到 `models/_workflow_keep/<类别>/`（物理留在 SSD，不经过联接），其余模型迁入仓库，原路径建联接 + D 端 yaml 让两类模型都可见。

> 局限：运行时下拉框动态选择、或 API 传参的模型中，JSON 里没写死文件名的解析不到，界面会列出"未找到的模型引用"供核对；这类需手动保留。

### ⚠ 已知问题：已迁移的「预留模型」当前仍从 E 盘加载，而非 SSD 副本

**现象**：工作流保留模式执行后，保留文件确实复制到了 SSD 的 `models/_workflow_keep/<类别>/`，D 端 yaml 也写了 `workflow_keep` 段；但对**已经迁移完成**的那一批，ComfyUI 实际加载的还是 E 盘联接里的那一份，SSD 副本并未被使用。下拉列表也不会出现两个重复条目。

**原因**（ComfyUI 侧加载顺序，非本工具 bug）：

1. `folder_paths.py` 先把 `models/loras`、`models/vae`、`models/diffusion_models`、`models/checkpoints`、`models/text_encoders` 等注册为**默认搜索根**，且排在列表前面。迁移后这些目录已变成指向 `E:\AIStore\ComfyModels\...` 的联接，所以默认根实际落在 E 盘。
2. D 端 yaml 的 `workflow_keep` 段是通过 `utils/extra_config.py` 的 `add_model_folder_path(..., is_default=False)` 注册的，被 **append 到搜索列表末尾**。
3. `get_full_path()` 按列表顺序返回**第一个命中**的路径（`folder_paths.py` 的 `get_full_path` / `recursive_search`）。于是同一文件名先在 E 盘默认根命中，`_workflow_keep`（SSD）那份永远轮不到。
4. 下拉去重：`get_filename_list_` 用 `set()` 按相对文件名去重，所以同名条目只显示一个（无害）。

> 例外：`LLM` 类别在 ComfyUI 里没有默认搜索根，只由 yaml 创建，因此 `_workflow_keep/LLM` 下的 3 个 `.gguf` 确实是走 SSD 加载的。

**手动处理（用户自行操作，无需改工具）**：把 `D:\Ai\ComfyUI_windows_portable\ComfyUI\extra_model_paths.yaml` 里 `workflow_keep` 段的 `is_default: false` 改成 `is_default: true`，`add_model_folder_path` 会把它 `insert(0)` 提到搜索列表最前，那批预留模型随即改为从 SSD 副本加载。**重启 ComfyUI 生效**；E 盘同名文件保留不动，只是不再被加载。

**工具侧修复（仅对将来重跑生效）**：`migrate_keep()` 现在用 `robocopy /XF` 把预留文件从 E 仓库排除，它们只存在于 SSD 的 `_workflow_keep`，默认（E 盘）路径找不到，自然回落到 SSD 副本——届时无需再改 yaml。本次已迁移的数据不自动回填，由使用者按上述手动方式处理。

## 注意

- 目标盘若是 HDD，模型加载会变慢（生成速度不受影响）；用热冷调优缓解。
- **热冷调优**：标准目录（diffusion_models/unet/loras/vae/text_encoders/clip…）只回热选中的单个文件到本地 `_hot` 文件夹（占用 = 该文件大小），其余模型仍通过原目录联接从 E 盘可见；D 端 `extra_model_paths.yaml` 的 `hot_models` 段由工具自动维护。用「撤销回热」可还原。
- 自定义目录（LLM/audiodit/Qwen3-TTS…）ComfyUI 的 yaml 映射不到，回热时只能整目录复制，界面会标注「整目录」；撤销时删本地副本并恢复联接。
- 回热的文件在 E 仓库和本地各有一份，下拉框可能出现两个同名条目（无害）；工作流保留模式同理。
- **工作流保留模式**：保留文件物理存于 `models/_workflow_keep/`，由 D 端 yaml 的 `workflow_keep` 段映射；整目录保留的（如 Qwen3-TTS）完全不动。此模式同样不删仓库副本。
- 工具不删除任何原始模型文件；E 旧安装的 18 GB 请在验证通过后再手动清理。
