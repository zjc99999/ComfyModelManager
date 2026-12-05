# ComfyModelManager · ComfyUI 模型迁移管家

可视化工具：把「磁盘体检 → 迁移规划 → 执行迁移 → 共享配置 → 验证 → 回滚 → 热冷调优 → 节点快照」全流程图形化。基于 Python 标准库 + 浏览器，**零第三方依赖**。

**版本 v1.0.0** · 想了解「为什么做 / 设计思想 / 如何实现」请看 [SMART_GUIDE.md](SMART_GUIDE.md)。

## 启动

双击 `run.bat`（或 `python server.py`），浏览器自动打开 `http://127.0.0.1:8770`。

- 优先使用系统 `python`；没有则回退到 `D:\Ai\ComfyUI_windows_portable\python_embeded\python.exe`。
- `mklink /J`、`robocopy` **不需要管理员权限**。
- 停止服务：在窗口按 Ctrl+C。

## 功能

| 步骤 | 功能 |
|---|---|
| ① 体检 | 扫描安装目录：磁盘容量/SSD-HDD 类型、模型目录大小、已有联接、yaml 状态、占用进程/端口 |
| ② 规划 | **双模式**：A 手动勾选目录（原方式，实时校验空间/冲突/HDD 风险、预览命令）；B 按常用工作流保留——扫描工作流 JSON，解析其模型依赖，把常用模型留在 SSD（存到 `models/_workflow_keep/`），其余迁移，并自动写 D 端 yaml |
| ③ 执行 | 二次确认后迁移，封装 `robocopy /MOVE /XJ /MT`，SSE 实时进度与日志 |
| ④ 配置 | 生成 `extra_model_paths.yaml`、自定义目录联接、多实例启动 `.bat`（端口隔离） |
| ⑤ 验证 | 检查链接目标、目录一致性、空间释放 |
| ⑥ 回滚 | 依据 `manifest.json` 反向迁移、删链接，撤销最近一次迁移 |
| ⑦ 热冷调优 | **单文件回热**：只把选中的模型复制到本地 `_hot` 文件夹，并自动给 D 端写 yaml，其余模型仍从 E 盘可见；可「撤销回热」还原。自定义目录（yaml 管不到）才整目录复制 |
| ⑧ 节点快照 | 独立的「⑧ 节点快照」标签页：导出/恢复 custom_nodes 清单、查看节点明细（配合 ComfyUI-Manager） |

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

## 注意

- 目标盘若是 HDD，模型加载会变慢（生成速度不受影响）；用热冷调优缓解。
- **热冷调优**：标准目录（diffusion_models/unet/loras/vae/text_encoders/clip…）只回热选中的单个文件到本地 `_hot` 文件夹（占用 = 该文件大小），其余模型仍通过原目录联接从 E 盘可见；D 端 `extra_model_paths.yaml` 的 `hot_models` 段由工具自动维护。用「撤销回热」可还原。
- 自定义目录（LLM/audiodit/Qwen3-TTS…）ComfyUI 的 yaml 映射不到，回热时只能整目录复制，界面会标注「整目录」；撤销时删本地副本并恢复联接。
- 回热的文件在 E 仓库和本地各有一份，下拉框可能出现两个同名条目（无害）；工作流保留模式同理。
- **工作流保留模式**：保留文件物理存于 `models/_workflow_keep/`，由 D 端 yaml 的 `workflow_keep` 段映射；整目录保留的（如 Qwen3-TTS）完全不动。此模式同样不删仓库副本。
- 工具不删除任何原始模型文件；E 旧安装的 18 GB 请在验证通过后再手动清理。
