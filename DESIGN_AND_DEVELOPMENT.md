# ComfyModelManager 设计与开发文档

> 本文记录工具的**由来、设计取舍、开发过程与关键技术决策**。面向想理解「为什么这样设计」的人。
> 面向日常操作请读 [USER_GUIDE.md](USER_GUIDE.md)；快速功能索引读 [README.md](README.md)；多实例架构讨论读 [ARCHITECTURE.md](ARCHITECTURE.md)。

---

## 1. 项目定位

ComfyModelManager 是一个**本地 Web 工具**（Python 标准库实现、零第三方依赖、单文件启动），解决三类问题：

1. **迁移**：把 ComfyUI 模型从 SSD 迁到 E 盘共享仓库，同时为「工作流依赖模型」保留 SSD 副本。
2. **多实例治理**：把 ComfyUI 基准目录当克隆源，按需派生「场景实例」，每个实例独立端口、独立节点、共享模型仓库。
3. **运维可视化**：体检、规划、执行、验证、回滚、日志、节点账本、工作流库、SSD 热池、启动器，统一在一个面板里。

设计口号：**不动原生 ComfyUI 目录结构、不写注册表、不做全局安装、所有状态可回滚**。

---

## 2. 由来与演进（问题驱动）

### 2.1 起点：磁盘与节点混乱

- 本机 `D:\Ai\ComfyUI_windows_portable` 是主力安装，模型最初都在 SSD 上，D 盘只剩 ~49.7 GB。
- 多个 ComfyUI 安装并存（D 主力 + E 第二套），模型重复、版本不一、节点冲突。
- 目标：把模型搬到 E 盘集中存放，SSD 只留热点；但不能破坏旧工作流对模型的引用。

### 2.2 v1.0.0：迁移管家（8 大功能）

首版实现体检 / 规划 / 执行 / 配置 / 验证 / 回滚 / 热冷调优 / 节点快照。核心机制：

- **规划**：扫描源 models 与仓库，按目录生成迁移计划；工作流依赖分析给出「保留文件」清单。
- **执行**：`robocopy /MOVE` 搬目录 → 原路径建 junction 指向 E 仓库 → 写 `extra_model_paths.yaml` 的 `workflow_keep` 段，让 SSD 副本优先命中。
- **日志**：`logs/app.log` 全程记录；每任务独立 `state/jobs/<jid>.log`；前端⑨面板可看全部或按任务过滤。

### 2.3 关键 bug：预留却「先全搬再拷回」

**现象**：规划了 30 个 SSD 保留文件，执行时却先把它们 copy 到 `_workflow_keep`，再把整个目录（含保留文件）`robocopy /MOVE` 到 E，最后写 yaml 指回 SSD。结果 E 盘多了 92 GB 冗余，且多一次跨盘 IO。

**修复**（`core/executor.py:migrate_keep`）：
- 迁移时对保留文件传 `robocopy extra=["/XF", *keep_names]`，**按文件名递归排除**，只留 SSD 一份。
- 复制保留文件时改用 `rel` 相对路径（保留嵌套子目录），修掉 6 个中文名 lora 因 basename 匹配失败而没真正预留的问题。
- 残留清理改为按路径比对，确保 junction 切换前源目录只剩应搬走的文件。

**教训**：用户已全量迁移后，不碰现有数据；修复只作用于未来执行。删除冗余文件须进回收站且逐文件校验 D 副本。

### 2.4 v0.x：多实例架构（用户 6 问定方向）

用户明确：实例按需动态建立；统一升级到最新 ComfyUI；工作流按场景隔离；SSD 也可建共享池；做总启动器；讨论稿先不执行。由此确定架构：

- **权威模型仓库** `E:\AIStore\ComfyModels`（全量、唯一真源）。
- **基准目录** `D:\Ai\ComfyUI_windows_portable`（只作克隆源，不日常使用）。
- **场景实例** `D:\Ai\00-ComfyUI-Instance\ComfyUI-<场景>`（从基准克隆，核心文件独立，节点/工作流各自维护）。
- **SSD 热池** `D:\AIStore\ComfyModels`（从 E 按需 copy2 升温，150 GB 硬上限）。

### 2.5 阶段化实施

| 阶段 | 内容 | 关键实现 |
|---|---|---|
| 1 | ⓪初始化 + ⑪总启动器 | `core/instances.py`，NTFS 硬链接共享 site-packages（5.3 GB → ~0.17 GB/实例） |
| 2 | ⑫节点注册表 | `core/nodes.py`，`git ls-remote` 解析依赖，冲突预警 |
| 3 | ⑬工作流库 | `core/workflows_lib.py`，场景自动分类、快照/回滚、模型解析 |
| 4 | ⑭SSD 共享池 | `core/ssd_pool.py`，copy2 升温不删 E、150 GB 上限、挂载 yaml |
| 5 | 只读全面验证 | 迁移完整性/断链/容量的只读核查（见 ARCHITECTURE §14） |
| 6 | 升级机制 + 基准启动确认 | `instances.upgrade_instance` / `rollback_upgrade`，前端二次确认 |

---

## 3. 架构与关键设计决策

### 3.1 目录与数据布局

```
ComfyModelManager/          # 工具自身（本仓库）
├── server.py               # HTTP 路由（标准库 http.server）
├── core/
│   ├── common.py           # 路径安全、robocopy、junction、日志、manifest
│   ├── scanner.py/planner.py/executor.py/snapshot.py/workflow.py  # 迁移核心
│   ├── instances.py        # 实例注册表、克隆、启停、代理、升级
│   ├── nodes.py            # 节点账本
│   ├── workflows_lib.py    # 工作流库
│   └── ssd_pool.py         # SSD 热池
├── web/{index.html,app.js,style.css}
├── state/                  # 全部可变状态（json/log/manifest）
└── logs/app.log            # 全局日志
```

**决策：状态全部落 `state/`**，单例进程无守护、无数据库。理由：本地单人工具，JSON 足够；崩溃后重启即可恢复视图。

### 3.2 路径安全（`common.check_path_safety`）

- 拒绝长度 < 4 的路径；拒绝系统卷根；硬编码屏蔽 `C:\Users\...\AppData` 与 `C:\Windows`。
- 所有 destructive 操作（rmtree、junction 删除、robocopy /MOVE）前都调用。
- **教训**：自测不能用系统 temp 目录（会被拒），改用 `state/` 下的临时子目录。

### 3.3 硬链接共享 site-packages

- 新实例克隆时：`site-packages` 下文件 `os.link()` 到基准（同一卷 NTFS），其余文件 `copy2`。
- 16 线程池并行创建链接（元数据密集，实测 ~4x 加速）。
- 物理成本从 ~5.5 GB/实例降到 ~0.17 GB。
- **注意**：pip 升级写新文件会断链，老实例保留旧版 → 引出「升级机制」需求。

### 3.4 多源兼容的 `resolve_root`

Portable 安装把 `models/` 和 `main.py` 放在嵌套 `ComfyUI/` 下。`resolve_root(path)` 检测：无 `models/` 但有 `ComfyUI/models/` → 返回嵌套根。所有配置/扫描/快照统一走此函数，避免路径错位。

### 3.5 升级机制（阶段 6）

**问题**：基准升级后，已存在实例的核心文件仍是旧版。

**设计**（`core/instances.py`）：
- `UPGRADE_PRESERVE` 白名单：`custom_nodes / models / input / output / user / temp / workflows / alembic_db / logs / .git` —— 实例数据永不触碰。
- 只同步 `ComfyUI/` 根下的**核心文件/目录**（`comfy/`、`nodes.py`、`main.py`、`comfyui_version.py` 等），逐文件按字节比对，只覆盖真正变化的文件。
- 先备份到 `<实例>/.upgrade/<时间戳>/`（含被删除的旧核心项），再替换；失败时从备份就地回滚。
- `rollback_upgrade(iid, backup_path)` 从备份恢复。
- 拒绝升级 `inst-default`（它就是克隆源）；实例运行中拒绝升级。
- 前端：⑪面板「从基准目录升级实例」卡片，先「预览变更」再「执行升级」；升级结果自动刷新实例表。

### 3.6 基准实例启动二次确认

`inst-default` 指向基准目录，不应日常使用。用户选择保留该实例，因此启动/重启它时弹出自定义确认框（Promise 版 `askConfirm`，不依赖原生 `confirm()`），明确警告基准目录用途；重启按钮标红、列表中加「基准目录·勿日常使用」徽章。

### 3.7 任务与日志

- `core/jobs.py`：内存任务表 + 磁盘 `state/jobs/*.json`/`*.log`；`event()` 同时写全局日志。
- 前端 `startJob(jid, onDone)` 轮询完成回调（替换早期固定 `setTimeout`，避免任务未完成就刷新）。
- ⑨日志面板：`/api/logs?job=&tail=&q=` 支持全部/按任务/关键词过滤。

---

## 4. 开发过程纪要（时间线）

1. **探查**：盘点 D/E 磁盘、两套 ComfyUI、模型分布；确认 D 主力 + E 第二套。
2. **v1.0.0**：8 功能迁移管家，本地验证跑通，git commit `cba0de2`，推送 GitHub `zjc99999/ComfyModelManager`（代理剥离 Bearer，改 token-in-URL 推送）。
3. **诊断**：用户问日志/预留/迁移完整性 → 只读分析四大结论，发现 92 GB 冗余与 6 个中文名 lora 未预留。
4. **修复**：前端日志面板、`migrate_keep` /XF 修复、6 个 lora 路径修复；语法检查通过。
5. **冗余清理**：用户授权后 24 个 E 冗余文件进回收站（92.09 GB），逐文件校验 D 副本。
6. **架构讨论**：用户 6 问 → ARCHITECTURE 讨论稿 → 逐轮确认定稿。
7. **阶段 1–5**：初始化/启动器 → 节点库 → 工作流库 → SSD 池 → 只读验证，每阶段隔离自测（14/14、23/23、27/27）。
8. **阶段 6**：升级机制 + 基准启动确认，隔离自测 ALL PASS，HTTP 冒烟通过。
9. **文档**：本文 + USER_GUIDE.md。

---

## 5. 安全与回滚原则

- **只读优先**：所有诊断/预览不写文件；执行前确认清单。
- **备份**：yaml 写前 `.bak`；升级前 `.upgrade/<时间戳>`；删除进回收站。
- **幂等**：配置、挂载、升级都可重复执行；`exists()` 检查避免覆盖。
- **拒绝越界**：`check_path_safety` + 绝对路径校验 + 路径正则过滤。
- **可观测**：每步写日志，任务事件驱动前端进度。

---

## 6. 已知限制

- 升级机制只同步 `ComfyUI/` 根下的核心项；`python_embeded/` 的升级需用户手动替换基准目录后重建实例。
- site-packages 硬链接在 pip 升级后会断链，不会自动重新共享。
- `inst-default` 仍注册在实例表（用户要求保留），启动有二次确认但不会阻止。
- 工作流库的「解析模型」依赖用户给出正确的 `models_path`（默认提示值指向基准目录）。
- 所有改动尚未 git commit（用户未要求）。
