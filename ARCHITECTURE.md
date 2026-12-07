# ComfyUI 多实例架构设计（讨论稿 v1.0）

> 状态：**设计已定稿；阶段 1（新建实例 + 总启动器）、阶段 2（节点注册表）、阶段 3（工作流库）、阶段 4（SSD 共享池）均已实施完成并通过隔离自测**，阶段 5（收尾验证）待推进。方向、关键参数、实施顺序均已由用户确认；路径 / 数字来自 2026-12-07 的只读盘点。
> v0.8 变更（2026-12-07）：阶段 4「⑭ SSD 共享池」已实施——新增 `core/ssd_pool.py`，按需升温（copy2 不删 E）/ 卸载 / 挂载实例（ssd_pool 段排在 shared_repo 之后，SSD 优先）/ 150 GB 硬上限；⓪ 初始化面板新增池路径 / 升温来源 / 容量上限配置。隔离自测 27/27 PASS。见 §4.2、§13。
> v0.9 变更（2026-12-07）：阶段 5 按用户选择执行**只读全面验证**，未改动任何系统文件。产出问题清单见 §14。
> v1.0 变更（2026-12-07）：阶段 6「实例升级机制 + 基准启动二次确认」已实施——`core/instances.py` 新增 `upgrade_instance`/`rollback_upgrade`（核心文件同步、白名单保留实例数据、`.upgrade/<时间>` 备份与回滚），⑪面板加升级卡片；`inst-default` 启动/重启弹自定义确认框。隔离自测 ALL PASS、HTTP 冒烟通过。见 §15。配套产出 DESIGN_AND_DEVELOPMENT.md / USER_GUIDE.md。
> v1.1 变更（2026-12-07）：`-old` 的物理 `_workflow_keep`（32 文件 / 112.86GB）以**同卷 Move**迁入 D SSD 池 `D:\AIStore\ComfyModels`，并登记 `state/ssd_pool.json`；`-old` 的 yaml 断链 `workflow_keep` 段改写为 `ssd_pool` 段（base_path 指向 D 池）。原 §0.2 的"空池起步"就此终结——池已非空，占 112.86GB / 150GB 上限见 §13.1。见 §2.4、§14、§13.1。
> v0.2 变更：根据用户第一轮 6 条回复调整方向——实例按需动态创建、全部升最新版、工作流按场景、新增 D 盘 SSD 共享库、三项工具逐条做、增加带代理配置的总启动器。
> v0.3 变更：根据用户第二轮 6 条回复**敲定所有开放参数**——D 池空池起步（A）、路径 `D:\AIStore\ComfyModels` 上限 150GB、实例路径 `D:\Ai\ComfyUI-<场景>`、总启动器集成进面板、代理"全局默认+每实例覆盖"且区分下载/API 两类、认可实施顺序。见 §0.2。
> v0.4 变更（2026-12-07）：阶段 1 实测通过（新建实例并成功启动、加载 E 盘模型）后，新增「⓪ 初始化」面板——把实例父目录等全部预设集中到一处配置。实例父目录默认值由 `D:\Ai` 改为 `D:\Ai\00-ComfyUI-Instance`（实例即 `D:\Ai\00-ComfyUI-Instance\ComfyUI-<场景>`）；克隆源 / 共享仓库 / 端口范围 / 两类代理也都在初始化面板可改，保存在 `state/config.json` 的 `setup` 键。见 §0.3、§4.3。
> v0.7 变更（2026-12-07）：阶段 3「⑬ 工作流库」已实施——新增 `core/workflows_lib.py`，场景归类 / 依赖提取 / 快照回滚 / 场景打包，隔离自测 23/23 PASS。见 §6.3、§12。
> v0.6 变更（2026-12-07）：补充 §6.2.1「节点注册表的定位与生命周期」——说明它是长期节点资产账本 + 冲突预警器，扫描源含 -old 与所有已注册实例，-old 删除后数据独立仍可用。
> v0.5 变更（2026-12-07）：阶段 2「⑫ 节点注册表」已实施——新增 `core/nodes.py`（纯标准库、只读扫描），扫描 custom_nodes 登记 git 地址 / 版本 commit / requirements 依赖、逐节点标记 0.47.0 兼容性、跨实例对比重复与独有节点、装新节点前的依赖冲突预警。实测扫描 -old 得 53 节点、13 个 git 源、37 个含依赖、发现 1 处依赖冲突。见 §6.2、§11。
> 初衷（用户原话要点）：工作流多、模型多、节点多，单一 ComfyUI 容易冲突；不常用工作流和模型占空间；希望动态管理"工作流 / 模型 / 节点 / Python 环境"并避免环境冲突。

---

## 0. 已确认的决策（用户 6 条回复，已并入本文）

| # | 用户回复 | 设计结论 |
|---|---|---|
| 1 | 实例由我动态建立；现在工作少，1 个没冲突就够，后面按需再建 | **不预设固定实例数量**。采用"实例注册表 + 按需创建"：默认 1 个实例；只有出现依赖冲突 / 场景隔离需要时才新建。见 §5 |
| 2 | 都升级到最新版 ComfyUI | **统一最新版 0.47.0**，不再保留 0.46.0 运行时。`-old` 降级为"资产源"（节点 / 工作流 / 模型），不是运行实例。见 §2.2、§8.3 |
| 3 | 工作流按场景，主要为了避免冲突 | 工作流按**场景**归档到对应实例；工作流库维护场景归属与依赖清单。见 §5.2 |
| 4 | SSD 热点能否在 D 盘也建一个共享模型库，按需配置 | **可行，采纳**。设计"D 盘 SSD 共享池"：E 仓库是权威全量，D 池是按需升温的缓存，实例通过 yaml 选择性挂载。见 §4.2、§6.4 |
| 5 | 三项都需要，一条一条做 | 三项都做，明确顺序：**新建实例 → 节点注册表 → 工作流库**，逐项验收。见 §6、§7 |
| 6 | 要总启动器，统一管理端口和启停，并可配置代理 | 新增"总启动器"：实例清单、端口分配、启停、状态、每实例代理配置。见 §6.5 |

### 0.2 第二轮 6 问的答复（v0.3 定稿参数，已并入全文）

| # | 问（v0.2 §9） | 用户答复 | 定稿结论 |
|---|---|---|---|
| 1 | D 池起步策略 A/B？ | 按建议 A | **空池起步**：`_workflow_keep` 不动，D 池从空开始按需升温，不复制 113 GB 种子。见 §4.2 |
| 2 | D 池路径 / 上限？ | `D:\AIStore\ComfyModels`，上限 150GB | 路径与 E 仓库同名同结构；**容量硬上限 150 GB**，接近上限预警、阻止继续升温。见 §4.2、§8 第 5 条 |
| 3 | 实例命名 / 位置？ | `D:\Ai\ComfyUI-<场景>` | 每个实例独立平铺在 `D:\Ai\`，名字用场景（如 `D:\Ai\ComfyUI-H3视频`、`D:\Ai\ComfyUI-Qwen图像`）。见 §4.3、§5 |
| 4 | 总启动器形态？ | 集成进 ComfyModelManager 面板 | 作为面板新增标签页（⑪ 总启动器），不另做独立工具。见 §6.5 |
| 5 | 代理粒度？ | 全局默认 + 每实例覆盖，区分"下载代理"和"API 代理" | 代理配置分两类：`download_proxy`（节点/模型下载走）与 `api_proxy`（ComfyUI API 调用走）；每类都是"全局默认 + 实例级覆盖"。见 §6.5 |
| 6 | 实施顺序认可？ | 认可 | 按 §7 阶段 1→5 顺序推进，逐条确认再动手 |

### 0.3 阶段 1 实测反馈与「⓪ 初始化」面板（v0.4）

- 用户实测反馈（2026-12-07）：阶段 1 新建的实例已成功启动，ComfyUI 正常加载 E 盘模型——阶段 1 验收通过。
- 用户随后要求：实例目录从 `D:\Ai\ComfyUI-<场景>` 改为 `D:\Ai\00-ComfyUI-Instance\ComfyUI-<场景>`；并建议做一个初始化界面，把目录及其它后续功能需要的预设集中配置。
- 采纳方案：**新增「⓪ 初始化」标签页**，把全部预设集中到一处；保存于 `state/config.json` 的 `setup` 键，`core/instances.py` 的 `setup_config()` 统一读取，所有下游（实例父目录、克隆源、共享仓库、端口范围、两类代理）都随之生效。见 §4.3、§6.6。

> 至此设计参数全部确定，§9 的开放问题已关闭。下一阶段按 §7 产出逐条实施清单。

---

## 1. 问题拆解：这是两个不同的问题

把"冲突"和"空间"混在一起解，会越理越乱。先分开：

| 痛点 | 真正原因 | 正确解法 |
|---|---|---|
| 节点 / Python 环境冲突 | pip 依赖地狱：A 节点要 `transformers 4.40`，B 要 `4.46`，同一解释器无法共存 | **环境隔离**（多套独立 python + 节点集） |
| 工作流冲突 | 工作流引用的节点版本 / 模型对不上 | 按场景分组 + 版本快照 |
| 不常用模型占空间 | 模型访问频率差异大，冷模型躺在 SSD | **冷热分层 + 两级共享仓库**（不删除） |
| 环境冲突 | 同上，依赖版本不可调和 | 独立解释器环境 |

**关键判断：在一个 Python 环境里，无论怎么"管理"都消除不了依赖版本冲突**，这是 pip 的固有限制。所以方向必须是"隔离"，而隔离的代价是"多套轻量环境"。反过来，隔离之后模型反而必须"共享"，否则空间会爆炸——这两件事是一体两面。

**结合回复①的修正**：隔离是"按需"能力，不是"一上来就分四套"。先用 1 个实例，工具持续观察；只有真的撞到冲突才派生新实例。因此"依赖冲突检测"成为触发新建实例的输入（见 §5.1、§6.2）。

---

## 2. 现状资产盘点（2026-12-07 只读实测）

### 2.1 磁盘
| 盘 | 容量 | 可用 |
|---|---|---|
| D: | 604.4 GB | 194.3 GB |
| E: | 895.6 GB | 224.7 GB |

### 2.2 ComfyUI 安装
| 项 | `-old`（原主力，0.46.0） | 新装（0.47.0） |
|---|---|---|
| 路径 | `D:\Ai\ComfyUI_windows_portable-old` | `D:\Ai\ComfyUI_windows_portable` |
| 版本 | 0.46.0 | 0.47.0（**统一目标版本**） |
| custom_nodes | 54 个 | 0（仅 `__pycache__`） |
| 工作流 | 56 个 | 0 |
| models 顶层 | 42 个目录 | 26 个（官方占位空目录） |
| junction | 38 个（→ E 仓库） | 0 个 |
| 真实模型文件 | 靠 junction + `_workflow_keep` | 仅 6 个 taesd 小文件（~14 MB） |
| 配置文件 | `extra_model_paths.yaml`（`workflow_keep` 段，is_default:true） | 无 |

**按回复②调整**：`-old` 不再是"保留的旧运行时"，而是**待拆解的资产源**：54 个节点、56 个工作流、38 个联接、有效 yaml。升级路径不是"整体升级 -old"，而是"新 0.47.0 实例按需补装节点 / 迁入工作流"，逐个验证兼容性。

### 2.3 共享模型仓库（E：权威全量）
`E:\AIStore\ComfyModels`：**444 个文件 / 251.5 GB**，由 `-old` 的 38 个 junction 暴露。

### 2.4 SSD 热点副本（D：现状）
`...portable-old\ComfyUI\models\_workflow_keep`：**32 个文件 / 112.9 GB**（工作流保留模型）。
> 注：其中 24 个在 E 盘的冗余副本已于 2026-12-05 删除（进回收站），SSD 这 24 份是**唯一副本**，务必保留。删除清单见 `state/delete_list.json`。
>
> **2026-12-07 更新（v1.1）**：这 32 个文件已从 `-old\ComfyUI\models\_workflow_keep` 以同卷 Move 迁入 `D:\AIStore\ComfyModels`（9 个类别目录原样保留），`-old` 侧 `_workflow_keep` 现为空。D 池自此非空（112.86GB / 150GB 上限）。详见 §13.1。

### 2.5 管理工具
`ComfyModelManager`（本项目，v1.0.0 + 本地未提交改动）：
- 已具备：体检、规划、迁移、配置（yaml + 自定义目录联接 + 多实例启动脚本）、验证、回滚、热冷调优、节点快照、日志查看（⑨）、迁移状态（⑩）。
- 模型层能力已够用；缺的是"工作流 / 节点 / 依赖"三个维度 + 总启动器（见 §6）。

### 2.6 已知问题（换目录引出，待收尾）
- `-old` 的 38 个 junction 仍有效（绝对目标指向 E 仓库，改名不影响）。
- `-old` 的 yaml 里 `base_path` 仍指向**新**目录，导致 SSD 热点段失效，需改指回 `-old`（或并入新的 D 池方案）。
- `qwen-tts → ...portable\...\Qwen3-TTS` 这个 junction 是断的（目标在新目录、不存在）。
- 新目录当前看不到任何旧模型 / 节点 / 工作流。

---

## 3. 设计原则（已按回复更新）

1. **按需隔离**：默认单实例；检测到冲突才派生实例，不预先铺开多套。
2. **单一权威源 + 两级缓存**：E 仓库是模型唯一权威全量；D 盘 SSD 池是按需升温的共享缓存（回复④）；实例只挂载，不持有副本。
3. **节点跨实例不共享目录**：共享即回到冲突；每个实例独立 `custom_nodes`。
4. **配置自动生成 + 可回滚**：junction / yaml / 启动脚本由工具生成并记入 manifest，可回滚。
5. **版本统一**：全部 0.47.0（回复②）；节点逐个验证兼容性，不带整体迁移。
6. **渐进迁移**：先让实例"看得见"全部资产，再按场景分流节点 / 工作流。

---

## 4. 目标架构

### 4.1 总体（按需实例）

```
        ┌──────────────────────────────────────────┐
        │  E:\AIStore\ComfyModels（权威全量库）      │
        │  444 文件 / 251.5 GB                      │
        └───────────────────┬──────────────────────┘
                            │ yaml 挂载（is_default）
        ┌───────────────────┼──────────────────────┐
        │                   │                      │
┌───────▼────────┐  ┌───────▼────────────┐   ┌─────────▼────────────┐
│ D 盘 SSD 共享池 │  │ 实例 1（默认）      │   │ 实例 N（按需派生）   │
│ D:\AIStore\... │  │ D:\Ai\00-...\ComfyUI-<场景>││D:\Ai\00-...\ComfyUI-<场景>│
│ 热点模型缓存    │◄─┤ 0.47.0             │   │ 0.47.0               │
│ 按需升温/卸载   │  │ 独立 python        │   │ 独立 python          │
│ 上限 150 GB     │  │ 独立节点/工作流    │   │ 独立节点/工作流      │
│ 实例可选挂载    │  │ 场景：当前在用     │   │ 场景：冲突时新建     │
└────────────────┘  └───────┬────────────┘   └─────────┬────────────┘
                            └──────────┬─────────────────┘
                          ┌────────────▼─────────────┐
                          │ ComfyModelManager        │
                          │ ⑨日志 / ⑩迁移状态        │
                          │ ①新建实例 ②节点注册表     │
                          │ ③工作流库 ④D池 ⑪总启动器 │
                          └──────────────────────────┘
```
**要点**：实例数量由用户动态决定（默认 1），路径统一 `<实例父目录>\ComfyUI-<场景>`（父目录由「⓪ 初始化」配置，默认 `D:\Ai\00-ComfyUI-Instance`）；D 池与 E 库都是"共享挂载"。**实例本身约 5.5 GB**（2026-12-07 实测）：`python_embeded` 5.38 GB（torch/cuDNN/CUDA 运行时，不可避免）+ `ComfyUI` 本体 0.11 GB + 节点/工作流。早期"约 1–2 GB"的估算漏算了内嵌 Python 运行时，已作废。

### 4.2 D 盘 SSD 共享池（回复④的核心设计）—— ✅ 已实施（v0.8）

**问题**：当前热点副本是 `_workflow_keep` / `_hot`，绑在单个实例的 models 目录下，别的实例用不到；而且位置分散。

**方案**：建一个**跨实例共享的 SSD 模型池**，例如 `D:\AIStore\ComfyModels`（与 E 仓库同名同结构，便于映射）。

| 层次 | 位置 | 角色 | 容量策略 |
|---|---|---|---|
| 权威全量 | `E:\AIStore\ComfyModels` | 所有模型的唯一真相源（251.5 GB） | 不删，持续增长 |
| SSD 共享池 | `D:\AIStore\ComfyModels` | 热点模型缓存，按需从 E 复制升温 | **硬上限 150 GB**，接近上限预警并阻止继续升温（v0.3 定稿） |
| 实例本地 | `<实例>\models` | 只放 junction / yaml 入口，不存模型 | 整实例约 5.5 GB（python 运行时占 5.38 GB） |

**工作机制**：
1. **升温**：用户在面板选模型 → 工具从 E 池 `copy2` 到 D 池（**不删 E**），记入 manifest。
2. **挂载**：需要加速的实例，其 yaml 加一个 `ssd_pool` 段指向 D 池；不需要的实例不加——这就是"按需配置"。
3. **卸载**：从 D 池删除某模型副本（E 仍在），或整个实例去掉 `ssd_pool` 段。
4. **优先级**：`ssd_pool` 段必须在 yaml 中排在 `shared_repo` 段**之后**（ComfyUI 的 `add_model_folder_path(is_default=True)` 是 `insert(0)`，后加载的段排最前 → SSD 命中优先）。这点已在之前"预留模型走 E 盘"的问题中验证过，务必避免重蹈覆辙。
5. **与现有 `_workflow_keep` 的关系（v0.3 已定：选项 A）**：
   - ✅ **采用选项 A（空池起步）**：`_workflow_keep` 继续留在 `-old` 不动，D 池从空开始按需升温。不复制 113 GB 种子，避免一次性吃掉 SSD 余量。
   - 选项 B（复制 32 个热点文件作种子）**不采用**；若未来 D 池机制跑通后确需合并，再单独评估。
   - 注意：这意味着初期 `_workflow_keep`（113 GB）与 D 池（从 0 增长）并存；D 池 150 GB 上限**不包含** `_workflow_keep` 的占用，两者要分开核算。

**收益**：任何实例只要"挂载 D 池"就能用 SSD 上的热点模型；不挂载就只读 E 全量。SSD 空间可控、模型零重复到实例本地。

### 4.3 实例结构（v0.3 定稿）
每个实例是一份 portable 目录（python_embeded + ComfyUI 本体 + 自己的节点 / 工作流），统一 0.47.0。由"新建实例"功能克隆生成。

**空间优化（2026-12-07 新增，已实施）**：`python_embeded\Lib\site-packages`（5.32 GB，其中 torch 3.95 GB）中的大块头文件（torch/cuDNN/CUDA dll）基本不随工作流 / 节点变化，**克隆时用 NTFS 硬链接（`os.link`）共享同一物理文件**，不复制、也不需要 junction。效果：每新实例物理占用从 **5.5 GB → 约 0.17 GB**（python 本体 + ComfyUI 本体 + 用户数据）；创建耗时约 **20 秒**（16 线程并行建链接），对比全量 robocopy 约 58 秒，快约 3 倍。

边界条件：
- 硬链接只能同卷（实例都在 D 盘，满足）；
- 共享基准是"当前新装"的 site-packages，保持只读语义；pip / ComfyUI Manager 升级走正常"删旧写新"会只断开该实例的链接，不影响其它实例（已实测）；但若有工具**原地截断改写**某个文件（如直接 `open(path,'w')`），所有实例会一起变（已实测确认这是硬链接的固有风险）；
- `ComfyUI/user/`、`custom_nodes/`、`extra_model_paths.yaml` 等用户数据**不共享**，仍逐实例复制；
- 资源管理器按逻辑大小显示每实例 5.5 GB，但**物理占用共享**，看卷级剩余空间才准。

**路径规范**：`<实例父目录>\ComfyUI-<场景>`。实例父目录由「⓪ 初始化」面板配置，默认值 `D:\Ai\00-ComfyUI-Instance`（v0.4 起，原为 `D:\Ai`）。
- 默认实例：当前新装 `D:\Ai\ComfyUI_windows_portable`（0.47.0）作为起点；后续可重命名为场景名或克隆派生。
- 实例示例（默认配置下）：`D:\Ai\00-ComfyUI-Instance\ComfyUI-H3视频`、`D:\Ai\00-ComfyUI-Instance\ComfyUI-Qwen图像`、`D:\Ai\00-ComfyUI-Instance\ComfyUI-TTS`。
- 修改父目录只影响**之后新建**的实例，不移动已建实例；如需迁移已建实例，请手动移动并在注册表（state/instances.json）里改 `path`。
- 场景名只允许安全字符（字母/数字/中文/短横/下划线），由工具校验，避免非法路径。

---

## 5. 实例与工作流的组织（按回复①③）

### 5.1 实例：按需动态创建，不预设数量

**默认状态**：1 个实例（当前新装 0.47.0），先用着。

**触发新建的条件**（满足任一）：
- 节点注册表 / 依赖预警发现同一实例内两个节点的依赖版本不可调和；
- 某场景的节点与现有实例节点冲突（如各要不同 `transformers`）；
- 用户主动隔离（如把实验性节点单独放）。

**新建流程**：总启动器 / 新建实例功能 → 克隆干净 portable（0.47.0）→ 分配端口 → 生成 yaml（E 全量 + 可选 D 池）→ 生成启动脚本 → 登记到实例注册表。此后按需补装节点、迁入工作流。

**没有"必须共存节点组"的预设**——因为实例是按需拆的，只有真冲突了才拆。若后续发现某几个节点总是要一起用，再把它们作为一组迁入同一实例。

### 5.2 工作流：按场景归档（回复③）

- 来源：56 个工作流在 `-old\user\default\workflows`。
- 归属：每个工作流标记一个"场景"标签（如 H3 视频 / Qwen 图像 / TTS / 杂项），迁入对应实例的 `user\default\workflows`。
- 由"工作流库"维护：场景归属、引用的模型清单、引用的节点清单、版本快照。
- 拆分粒度按场景（回复③明确），不按客户 / 项目。
- 未分类 / 临时工作流放一个"默认实例"的 `misc` 分组，不强拆。

---

## 6. 工具演进：ComfyModelManager 待建能力

按回复⑤⑥，四项能力逐条做：

### 6.1 ① 新建实例（先做）
- 一键克隆干净 portable（统一 0.47.0）→ 命名 → 分配端口 → 生成 yaml（E 全量 + 可选 D 池）→ 生成启动脚本 → 登记到实例表。
- 复用现有 `④配置` 的 yaml / 联接 / bat 生成零件，改动量小、见效快。
- 支持"从资产源补装节点 / 迁入工作流"的引导（供后两项使用）。

### 6.2 ② 节点注册表（第二做）—— ✅ 已实施（v0.5）
- 扫描每个实例的 `custom_nodes`，记录：节点名、版本 / commit、来源 URL、`requirements.txt` / pyproject 依赖、是否已验证兼容 0.47.0。
- 跨实例对比：哪些节点重复、哪些只在某实例（界面展示重复 / 独有节点统计）。
- **依赖冲突预警**：扫描 requirements，装新节点前贴入其 requirements 文本，启发式比对精确版本 / 上下界冲突——这是"触发新建实例"的判定依据（§5.1）。
- "从 -old 批量导入节点清单"入口：以资产源 `asset-old` 扫描登记（只登记，不自动安装；逐节点标记兼容性）。
- 实测（2026-12-07）：扫描 -old 得 53 节点（其中 13 个 git 源、37 个含依赖），自动发现 1 处依赖冲突；解析纯标准库，不启动 git 子进程（直接读 `.git/config`）。
- 数据存 `state/nodes.json`（节点清单 + 最近扫描时间），扫描 / 验证 / 移除 / 冲突检查经 `/api/nodes*` 路由。见 §11。

#### 6.2.1 节点注册表的定位与生命周期（为什么 -old 删了它仍有用）

用户提问（2026-12-07）：节点注册表主要作用？扫描源只有 -old 吗？等节点慢慢迁到新实例、-old 删除后，它还有用吗？

**主要作用**——它是"节点资产的账本 + 冲突预警器"，不是"旧节点的临时清单"：
1. **资产盘点**：-git 地址、版本/commit、requirements 依赖、0.47.0 兼容性逐节点留档，知道手里有什么、能不能用。
2. **装前预判**：装新节点前贴 requirements，比对已装节点的版本约束，提前发现不可调和的依赖（如 `pynini==2.2.0` 与已装 `2.1.6/2.1.5`）→ 决定是否要派生新实例隔离（§5.1）。
3. **跨实例治理**：统计哪些节点重复、哪些只在某实例，随实例增减持续有用。

**扫描源不止 -old**：前端来源下拉既有「资产源 -old」，也有**每一个已注册实例**（数据来自 `/api/instances`），可随时扫描任一实例的 `custom_nodes` 刷新账本。`-old` 只是当前唯一的"存量节点来源"，不是注册表的数据源本身。

**-old 删除后依然有用**：
- 数据早已落到 `state/nodes.json`，与 `-old` 目录是解耦的；删 -old 只是少了一个可扫描来源，账本与预警逻辑照常工作。
- 迁移期用它做"从旧世界搬到新世界"的兼容性判定与补装引导；迁移完成后它转为**长期治理工具**：管当前所有实例、装新节点前查冲突、避免再犯依赖地狱。
- 逐步弃用 -old 的正确顺序：先把节点迁到实例并逐个标记兼容 → 用注册表确认没有遗漏 → 再删 -old → 以后只扫描各实例。

### 6.3 ③ 工作流库（第三做）—— ✅ 已实施（v0.7）
- 归档 56 个工作流到各实例，维护场景标签。
- 生成每个工作流的依赖清单（引用哪些模型 / 节点），供节点注册表与模型冷热联动。
- 版本快照 + 回滚；支持"按场景打包导出 / 导入"。
- **实施细节（2026-12-07）**：新增 `core/workflows_lib.py`（纯标准库），扫描来源含资产源 -old 与所有已注册实例；场景自动归类（TTS语音 / H3视频 / 音乐 / Qwen图像 / 杂项，更具体规则优先，可手动覆盖）；提取模型文件名、节点类型与自定义节点包（cnr_id/aux_id）、sha256。快照写 `state/workflow_snapshots/<id>/`，回滚按序号恢复；按场景导出 zip（含 manifest）到 `state/workflow_exports/`，导入到目标实例时按路径写入并保留子目录。目录存 `state/workflows_lib.json`。
- 实测扫描 -old 得 51 个工作流（场景分布：TTS语音14 / Qwen图像13 / H3视频9 / 音乐3 / 杂项12）；隔离自测 23/23 PASS。见 §12。

### 6.4 ④ D 盘 SSD 共享池管理（空池起步，上限 150 GB）
- 模型升温 / 卸载（E → D copy，**不删 E**）；**硬上限 150 GB**，接近上限预警并阻止继续升温，超限需先卸载其它模型。
- 挂载开关（按实例）：实例的 yaml 是否加 `ssd_pool` 段（段顺序在 `shared_repo` 之后以确保 SSD 优先）。
- 与现有"热冷调优"整合；`_workflow_keep`（113 GB）保持独立，不并入 D 池容量核算（§4.2 选项 A）。

### 6.5 ⑤ 总启动器（集成进面板，⑪ 标签页；v0.3 定稿）
- **形态**：作为 ComfyModelManager 面板新增标签页「⑪ 总启动器」，不另做独立工具（回复④）。
- **实例清单**：注册所有实例（名称、路径 `<实例父目录>\ComfyUI-<场景>`，父目录由「⓪ 初始化」配置，默认 `D:\Ai\00-ComfyUI-Instance`、端口、场景、代理配置、备注）。
- **端口管理**：端口冲突检测，从 8188 起自动分配；显示占用。
- **启停控制**：启动 / 停止 / 重启；记录 PID，核对进程存活；停止按 PID 结束。
- **状态展示**：运行中 / 已停止、端口、PID、启动时间；可选聚合日志入口。
- **代理配置（全局默认 + 每实例覆盖，分两类）**：
  - `download_proxy`：用于节点 / 模型下载（pip、git、HuggingFace 等），默认 `http://127.0.0.1:3067`。
  - `api_proxy`：用于 ComfyUI API 调用 / 外部 API 请求，可与下载代理不同。
  - 两类都遵循"全局默认 + 每实例覆盖"：实例未设则用全局值，设了则覆盖。
  - 注入方式：进程启动时把对应代理写入环境变量（`HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY`）；`NO_PROXY` 始终含 `127.0.0.1,localhost`，避免本地回环被代理影响。
- 实现：不引入常驻守护进程，首版由面板 spawn 子进程 + 状态文件（manifest）记录 PID；后续如需守护再单独设计。

---

## 7. 实施路线（v0.3 定稿，用户已认可顺序）

> 设计阶段已全部完成（两轮 6 问 + 6 问均已答复，参数全部确定）。以下顺序用户已明确认可，**尚未开始实施**；逐条推进，每条完成先交用户确认再进入下一条。

- **阶段 1 · ① 新建实例 + ⑤ 总启动器**：先把"建实例、管端口、启停、两类代理"跑通；用当前 0.47.0 作为默认实例，验证 E 全量可见。产出面板新增「⑪ 总启动器」标签页。
- **阶段 2 · ② 节点注册表**：✅ 已实施（v0.5，见 §11）。登记 53 个旧节点、验证 0.47.0 兼容性、实现依赖冲突预警，跑通"冲突 → 派生新实例"闭环。
- **阶段 3 · ③ 工作流库**：56 个工作流按场景归档到 `<实例父目录>\ComfyUI-<场景>`（默认 `D:\Ai\00-ComfyUI-Instance\ComfyUI-<场景>`），生成依赖清单。
- **阶段 4 · ④ D 盘 SSD 共享池**：✅ 已实施（v0.8，见 §13）。空池起步，升温 / 卸载 / 挂载 / 150 GB 上限控制，与热冷调优整合；`_workflow_keep` 保持独立不并入。
- **阶段 5 · 收尾与验证**：修 `-old` yaml `base_path`、`qwen-tts` 断链；全面验证后再考虑是否处理 `-old` 与回收站。
- **阶段 6（可选）· 容器化**：需要远程 / 多用户时再评估 Docker / WSL2；现阶段 GPU 直通摩擦大，不建议。

**验收方式**：每完成一条，先只读核实 + 局部测试，再交用户确认，不批量推进。

---

## 8. 风险与注意事项

1. **SSD 热点副本是唯一副本**：那 24 个已删 E 盘冗余的模型只在 `-old\_workflow_keep`。任何迁移 / 清理前先确认 SSD 副本在。
2. **不要把 `-old` 当垃圾删**：54 节点 / 56 工作流 / 有效联接都在里面，是资产源；等新实例全部验证可用后再处理。
3. **版本统一后的节点兼容性（按回复②调整）**：0.46.0 不再作为运行时保留。旧节点搬到 0.47.0 **必须逐个验证**，不能整体复制（换版本本就因为节点报错）；不兼容的留在资产源，或派生新实例隔离。
4. **yaml 段顺序决定加载优先级**：`is_default:true` 的段会 `insert(0)`，后加载的排最前。要让 D 池 / SSD 优先，对应段要放在 yaml 靠后位置——之前"预留模型走 E 盘"就是栽在这里。
5. **D 盘余量**（v0.3 更新）：D 剩 194 GB。D 池**硬上限 150 GB** 已定；`_workflow_keep`（113 GB）独立核算、不并入。两者相加约 263 GB，接近 D 盘容量，需持续监控余量，D 池接近上限时优先卸载冷模型再升温。**实例本身已用硬链接共享 site-packages，新增 1 个实例物理占用约 0.17 GB**（不再是 5.5 GB，见 §4.3），D 盘余量不再是瓶颈。
6. **回收站**：E 盘那 92 GB 还在回收站（配额临时提到 100 GB），确认无误后再清空。
7. **代理注入范围**（v0.3 更新）：两类代理（`download_proxy` / `api_proxy`）都遵循"全局默认 + 每实例覆盖"；`NO_PROXY` 始终含 `127.0.0.1,localhost`，避免本地回环（127.0.0.1:8188 ComfyUI API）被代理影响；只给需要的实例注入。

---

## 9. 开放问题状态

v0.2 §9 的 6 个问题已由用户第二轮答复**全部关闭**（见 §0.2）：

| # | 问题 | 结论 |
|---|---|---|
| 1 | D 池起步策略 | 选项 A（空池按需升温），不复制 113 GB 种子 |
| 2 | D 池路径 / 上限 | `D:\AIStore\ComfyModels`，硬上限 150 GB |
| 3 | 实例命名 / 位置 | `<实例父目录>\ComfyUI-<场景>`，父目录由「⓪ 初始化」配置，默认 `D:\Ai\00-ComfyUI-Instance`（v0.4；原 v0.3 定稿为 `D:\Ai`） |
| 4 | 总启动器形态 | 集成进 ComfyModelManager 面板（⑪ 标签页） |
| 5 | 代理粒度 | 全局默认 + 每实例覆盖，区分 `download_proxy` / `api_proxy` |
| 6 | 实施顺序 | 认可 §7 阶段 1→5 |

**无剩余待定设计问题**。下一动作：按用户确认进入阶段 1，产出「新建实例 + 总启动器」的详细实施清单（仍需用户点头才开始写代码）。

---

## 10. 阶段 1 实施清单（新建实例 + 总启动器）—— ✅ 已实施（2026-12-07）

> 用户确认后已按本清单实施完成。实际文件：新增 `core/instances.py`；`server.py` 新增路由；`web/{index.html,app.js}` 新增 ⑪ 标签页；`README.md` 更新。24 项隔离自测全 PASS，HTTP 冒烟通过。下面保留原计划作为实施对照。

### 10.1 新增数据文件
- `state/instances.json`：实例注册表。每个实例一条：`{id, name, path, port, scene, proxy:{download,api}, pid, started_at, created_at, note}`。
- 全局代理默认值也存这里（或 `state/config.json`，选择一个）：`defaults.download_proxy` / `defaults.api_proxy`。

### 10.2 后端（server.py + 新 core/instances.py）
- `core/instances.py`：
  - `list_instances()` / `add_instance()` / `update_instance()` / `remove_instance()`（只改注册表，不删实例目录）。
  - `create_instance(name, scene, port)`：校验场景名安全字符 → 克隆干净 0.47.0 portable 到 `<实例父目录>\ComfyUI-<场景>`（父目录由「⓪ 初始化」配置，默认 `D:\Ai\00-ComfyUI-Instance`）→ 生成 yaml（E 全量 `shared_repo`，可选 D 池 `ssd_pool` 段）→ 生成启动脚本 → 登记。复用 `executor.configure()` 的 yaml / bat 零件。
  - `start_instance(id)` / `stop_instance(id)` / `instance_status(id)`：spawn 子进程、记 PID、`NO_PROXY` 含回环、按两类代理注入环境变量。
  - `alloc_port()`：从 8188 起找未占用端口。
- `server.py` do_POST 新增路由：`/api/instances/list` `/api/instances/create` `/api/instances/start` `/api/instances/stop` `/api/instances/update` `/api/proxy/defaults`。全部走 jobs 异步 + event 日志（符合已有模式）。

### 10.3 前端（index.html / app.js / style.css）
- 新增标签「⑪ 总启动器」+ `section#panel-launcher`。
- 面板含：实例表格（名称/路径/端口/场景/状态/PID/启停按钮）、「新建实例」表单（场景名、端口自动分配、是否挂 D 池）、代理配置区（全局默认 + 每实例覆盖；分下载代理 / API 代理两行）。
- app.js 加 `loadInstances()` / `doCreateInstance()` / `doStartInstance()` / `doStopInstance()` / `loadProxyDefaults()`，tab 监听加 `if(b.dataset.tab==='launcher') loadInstances()`；风格复用现有 table/badge/card。

### 10.4 约束 / 不改的东西
- 不碰 `D:\Ai\ComfyUI_windows_portable-old`（资产源）、E 仓库、D 池、回收站——阶段 1 只读它们来验证 E 全量可见。
- 统一 0.47.0；克隆源用当前新装 `D:\Ai\ComfyUI_windows_portable`，不整体复制旧节点。
- 代理只注入进程环境变量，不改 git / PowerShell 全局配置。

### 10.5 验收
1. 建一个测试实例，检查路径 `<实例父目录>\ComfyUI-<场景>`（默认 `D:\Ai\00-ComfyUI-Instance\ComfyUI-<场景>`）、yaml 指向 E 仓库、启动脚本可用。（2026-12-07 已由用户实测通过：实例成功启动并加载 E 盘模型。）
2. 面板启停该实例，端口无冲突，PID 状态正确。
3. 设两类代理（全局 + 实例覆盖），启动后核对进程环境变量符合预期且 `NO_PROXY` 含回环。
4. 只读确认新实例能看到 E 仓库 444 个模型。
5. 全部通过后再交用户确认，进入阶段 2（节点注册表）。

---

## 11. 阶段 2 实施记录：节点注册表（✅ 2026-12-07）

- 新增 `core/nodes.py`（纯标准库、只读）：
  - `scan_install(comfy_root, source, label)`：扫描 custom_nodes，逐节点提取名称、git 地址（读 `.git/config`，不启动 git 子进程）、commit / 版本（pyproject）、requirements / pyproject 依赖、体积；按 source 替换式登记到 `state/nodes.json`。
  - `find_conflicts(nodes)`：按规范化包名比对 `==`、`!=`、上下界（`>=`/`<=`/`>`/`<`），启发式识别"版本不一致 / 精确版本被排除 / 下限高于上限"，排除同一节点内部与单节点误报。
  - `compare_instances(nodes)`：跨实例统计重复 / 独有节点、各来源节点数。
  - `check_requirements(text, include_asset)`：贴入待装节点的 requirements，预判与已装节点的冲突，输出"冲突 / 无冲突"——即"冲突 → 派生新实例"的判定输入。
  - `set_verified(name, verified, note)` / `remove_node(name, source)`：逐节点标记 0.47.0 兼容性 / 从注册表移除（不改磁盘文件）。
- `server.py` 新增路由：`GET /api/nodes`、`POST /api/nodes/scan`（异步任务）、`/api/nodes/verify`、`/api/nodes/remove`、`/api/nodes/check`。
- 前端「⑫ 节点注册表」标签页：来源下拉（资产源 -old + 已注册实例）、扫描 / 刷新、节点表格（含兼容性标记按钮）、依赖冲突列表、requirements 粘贴检查框。
- 隔离自测（临时注册表，测后恢复真实文件）：14 项全 PASS（解析 / 冲突检测 / 对比 / 验证持久化 / 移除 / 冲突预判 / 真实 -old 扫描 53 节点、13 git 源、37 含依赖、发现 1 处冲突）。
- 未触碰磁盘上的任何节点、E 仓库、D 池、回收站；只读扫描。

---

---

## 12. 阶段 3 实施记录：工作流库（✅ 2026-12-07）

- 新增 `core/workflows_lib.py`（纯标准库）：
  - `scan_source(comfy_root, source, label)`：扫描工作流，按 source 替换式登记到 `state/workflows_lib.json`；每个工作流记录名称 / 相对路径 / 场景 / 模型文件名依赖 / 模型目录引用 / 节点类型 / 自定义节点包（cnr_id、aux_id）/ sha256。
  - 场景自动归类 `_guess_scene()`：TTS语音 / H3视频 / 音乐 / Qwen图像 / 杂项，更具体规则优先（避免 "Qwen3-TTS" 被泛化的 "qwen" 吞进图像类），可手动覆盖（scene_override）。
  - `set_scene()` / `resolve_models(wid, models_path)` / `snapshot_workflow()` / `list_snapshots()` / `restore_snapshot(wid, index)`：场景改写、模型依赖解析、逐工作流快照（写 `state/workflow_snapshots/<id>/<时间戳>.json`）、按序号回滚。
  - `export_scene(scene)` / `import_bundle(zip_path, instance_id)`：按场景打包 zip（含 manifest）到 `state/workflow_exports/`，导入到目标实例按路径写入并保留子目录。
- `server.py` 路由：`GET /api/workflow-lib`、`/api/workflow-lib/snapshots?id=`；`POST /api/workflow-lib/{scan,scene,resolve-models,snapshot,restore,export,import}`。
- 前端「⑬ 工作流库」标签页：来源下拉（资产源 -old + 已注册实例）、场景分布统计、工作流清单（场景筛选、场景下拉改写、快照 / 解析模型 / 回滚按钮）、场景打包导出 / 导入到实例。
- 隔离自测（临时目录，测后恢复真实 catalogue）：**23/23 PASS**。实测扫描 -old 得 51 个工作流（场景分布 TTS语音14 / Qwen图像13 / H3视频9 / 音乐3 / 杂项12）；快照 / 回滚恢复字节一致；zip 含 manifest + 工作流；重复扫描不产生重复记录。
- 关键 bug 修复：`snapshots` 初始值由 `0`（int）改为 `[]`，否则快照时 `'int' object has no attribute 'append'`；场景规则顺序调整（TTS 优先于泛化 Qwen）。
- 未触碰 E 仓库 / D 池 / 回收站；除用户显式回滚 / 导入外不改动原工作流文件。

---

## 13. 阶段 4 实施记录：SSD 共享池（✅ 2026-12-07）

- 新增 `core/ssd_pool.py`：`status()` / `list_candidates(category)` / `promote(rel)` / `demote(rel)` / `mount(iid)` / `unmount(iid)`。清单存 `state/ssd_pool.json`，路径 / 来源 / 上限读 ⓪ 初始化（state/config.json 的 setup 键）。
- 升温 `shutil.copy2` 从仓库 → SSD 池，**不删 E 源**；写清单（rel/size/src/time）。安全校验：相对路径拒绝 `..`、绝对路径、未知类别（必须在 common.YAML_MAP），且拒绝重复升温。
- 容量硬上限：升温前 `dir_stats(pool).size_gb + 文件 GB > limit_gb` 即拒绝（默认 150 GB，可在初始化改），避免吃掉 SSD 余量。`_workflow_keep`（113 GB）独立核算、不并入。
- 挂载：`ssd_pool` 段追加到实例 yaml **末尾**（排在 shared_repo 之后），ComfyUI `add_model_folder_path(is_default=True)` 是 `insert(0)`，后加载段排最前 → SSD 命中优先（吸取"预留模型走 E 盘"教训）。备份原 yaml 为 `.bak`；卸载移除该段。
- ⓪ 初始化面板新增三项：SSD 共享池目录（默认 `D:\AIStore\ComfyModels`）、升温来源仓库（留空 = shared_repo / E）、容量上限（150 GB）。**未创建实际池目录**：空池起步，升温首个模型时自动建。
- server 路由：GET `/api/ssd-pool`、`/api/ssd-pool/candidates?category=`；POST `/api/ssd-pool/promote|demote|mount|unmount`（走 jobs 异步任务）。前端新增 ⑭ 标签页。
- 隔离自测（临时目录）：**27/27 PASS**（配置持久化 / 相对路径拒绝 / 空池状态 / 候选排序 / 路径穿越拒绝 / 重复升温拒绝 / 容量上限拦截 / 嵌套路径 / 卸载仅删池副本 / 挂载段顺序与 is_default / 幂等卸载）。未对真实 E 仓库 / D 池 / 实例做任何写入；HTTP 冒烟确认新路由与前端加载正常。

### 13.1 池子落地：把 `-old` 的 `_workflow_keep` 迁入 D 池（2026-12-07，v1.1）

用户任务（m06017「动手」，方案 B：移动）：把 `-old` 里独有的物理模型直接迁入 D 池，**不复制、不额外占空间**。

- 背景：`-old\ComfyUI\models` 下 38 个目录是 junction 指向 E，唯一物理数据是 `_workflow_keep`（32 文件 / 112.86GB），其中 28 个大模型是 E 仓库没有的独有副本（H3 / Qwen3VL / seedvr2 / yue2 / qwen_image 等）。此前"空池起步"的 D 池一直未建。
- 可行性核实：`-old\...\_workflow_keep` 与目标 `D:\AIStore\ComfyModels` 同在 D: NTFS 卷 → 同卷 `Move-Item` 是目录项改名，不复制文件内容、不额外占空间。
- 执行：将 `_workflow_keep` 下 9 个类别目录（checkpoints 2 / diffusion_models 10 / latent_upscale_models 1 / LLM 3 / loras 7 / text_encoders 2 / unet 1 / vae 5 / vae_approx 1，**共 32 文件**）移入 `D:\AIStore\ComfyModels\`。前后文件数 / 容量一致（32 / 112.86GB），源剩余 0 文件；D 盘空闲 212.47GB → 212.47GB 不变，证实同卷改名。
- 登记：`state/ssd_pool.json` 的 `promoted` 从 0 → 32 条（rel/size_gb/src/time；src 对 E 命中写实际 E 路径，否则写 `<moved from -old/_workflow_keep>`）。工具 `ssd_pool.status()` 复核：`used_gb=112.857 / limit_gb=150 / pct=75.2 / files=32`。
- `-old` yaml：`D:\Ai\ComfyUI_windows_portable-old\ComfyUI\extra_model_paths.yaml` 备份为 `.bak` 后，移除失效的 `workflow_keep` 段（base_path 曾误指新装目录），改写为单一 `ssd_pool` 段（base_path `D:\AIStore\ComfyModels`，`is_default: true`，9 类全登记）。9 个类别均验证在 yaml 中；`-old` 直接读 yaml 即可优先用 D 池模型，E 全量库仍作底层回落。
- 边界：`promoted` 清单是工具账本，`-old` 未注册进 `state/instances.json`，故 `ssd_pool.status().mounted_instances` 不含 `-old`（不影响 ComfyUI 按 yaml 加载）。此前诊断出的 6 个中文名 loras（如 NSFW-Image-Edit-V3）只在 E 仓库、不在 `_workflow_keep`，故不在池中，属正常。新实例走工具 `mount()` 时仍只会写白名单类别，LLM 需手动补 yaml 段。

---

## 14. 阶段 5 只读全面验证（✅ 2026-12-07）

用户选择「只做只读全面验证」：`-old` yaml、qwen-tts 断链、回收站均交用户手动处理，本次**未改动任何文件**。核查结果：

**容量**：D 已用 391.9 GB / 剩 212.5 GB；E 已用 680.1 GB / 剩 215.5 GB。SSD 池与 `00-ComfyUI-Instance` 目录均不存在（空池起步 + 用户实测实例未留存），符合预期。

**迁移完整性**：E 仓库 444 个文件；`-old` 的 38 个 junction 全部有效指向 `E:\AIStore\ComfyModels\...`；`_workflow_keep` 保留 32 个文件（SSD 侧）。迁移数据完好。

**待用户手动处理的问题**：

1. **`-old` 的 `workflow_keep` yaml 段 base_path 失效**：`D:\Ai\ComfyUI_windows_portable-old\ComfyUI\extra_model_paths.yaml` 的 `workflow_keep.base_path` 仍指向 `D:\Ai\ComfyUI_windows_portable\ComfyUI\models`（新装目录），其下 `_workflow_keep` 不存在；真正的 32 个保留文件在 `-old\ComfyUI\models\_workflow_keep`。若用 `-old` 启动，需把 base_path 改回 `-old\ComfyUI\models`（或按用户前述手动方式合并处理）。
2. **`-old` 的 qwen-tts junction 断链**：`-old\ComfyUI\models\qwen-tts` → `D:\Ai\ComfyUI_windows_portable\ComfyUI\models\Qwen3-TTS`，该目标不存在（新装无此目录）。`-old` 另有 `Qwen3-TTS` junction → E 仓库是正常的。
3. **回收站**：D/E 回收站当前均为空（0 GB）——此前删的 24 个冗余文件（92.09 GB）应已被清空，无需再处理。

**状态文件**：实例注册表仅 `inst-default`（指向新装 0.47.0、端口 8188）；SSD 池清单不存在（空池）；节点账本 53 节点、工作流库 51 条记录。管理器端口 8770 正常监听；8188–8200 无 ComfyUI 实例在运行。

---

## 15. 阶段 6 实施记录：实例升级机制 + 基准启动确认（✅ 2026-12-07）

用户任务（m05769）：①加升级处理机制；②基准实例不移除，给 8188 启动加二次确认；③产出设计开发文档 + 用户使用说明。

**升级机制**（`core/instances.py`）：
- `UPGRADE_PRESERVE` 白名单：`custom_nodes / models / input / output / user / temp / workflows / alembic_db / logs / .git` —— 实例数据永不触碰。
- `upgrade_instance(iid, dry_run=False, jid=None)`：读 `comfyui_version.py` 版本；只同步 `ComfyUI/` 根下核心项，逐文件字节比对；先备份到 `<实例>/.upgrade/<时间戳>/`（含 stale 删除项）再替换；失败就地回滚；拒绝 `inst-default` 与运行中实例。
- `rollback_upgrade(iid, backup_path, jid=None)`：从备份恢复核心项。
- `server.py`：`/api/instances/upgrade/preview`、`/api/instances/upgrade`、`/api/instances/upgrade/rollback`（后两者走 jobs 异步）。
- 前端⑪：「从基准目录升级实例」卡片（选实例 → 预览变更 → 执行升级），结果自动刷新实例表。
- 隔离自测（temp 目录，PATCH setup/registry）：PREVIEW / UPGRADE / ROLLBACK 全 PASS；HTTP 冒烟：`/api/ping`、`/api/instances` 正常，升级 `inst-default` 返回 400 预期拒绝，index.html 含升级卡片与确认弹窗。

**基准启动确认**：`inst-default` 启动/重启弹 Promise 版 `askConfirm`（不依赖原生 confirm），警告基准目录用途；列表加「基准目录·勿日常使用」徽章，操作按钮标红。

**文档**：`DESIGN_AND_DEVELOPMENT.md`（设计/开发全过程）、`USER_GUIDE.md`（日常操作），README 加文档入口与升级说明。

---

> 本文为讨论稿 v1.0（设计定稿 + 阶段 1/2/3/4/6 实施记录 + 阶段 5 只读验证）。方向、参数、顺序均已确认。阶段 1（新建实例 + 总启动器）已实施且用户实测通过；阶段 2（节点注册表）已实施并通过隔离自测（定位见 §6.2.1）；阶段 3（工作流库）已实施并通过 23/23 隔离自测；阶段 4（SSD 共享池）已实施并通过 27/27 隔离自测；阶段 5 只读验证已完成，两项断链交用户手动处理；阶段 6（升级机制 + 基准启动确认）已实施并自测通过。其余系统目录（-old、E 仓库、D 池、回收站）未触碰。
