"""Plan migration: capacity validation, conflict detection, command preview."""
from __future__ import annotations

import os
from pathlib import Path

from . import common, scanner


def build_plan(src_models: str, repo: str, dirs: list[str], strategy: str = "all") -> dict:
    src = Path(src_models)
    dst = Path(repo)
    selected = []
    for name in dirs:
        if name not in common.ALL_DIRS and not re_safe(name):
            raise common.SafeError(f"非法目录名：{name}")
        p = src / name
        if not p.exists():
            continue
        st = common.dir_stats(p)
        selected.append({"name": name, "size_gb": st["size_gb"], "files": st["files"]})
    total_gb = round(sum(d["size_gb"] for d in selected), 2)

    repo_info = common.disk_info(dst.drive)
    if repo_info:
        repo_info["type"] = common.physical_disk_type(dst.drive)
    free_gb = repo_info["free_gb"] if repo_info else 0.0
    conflicts = []
    if dst.exists():
        for d in selected:
            target = dst / d["name"]
            if target.exists() and any(target.iterdir()):
                conflicts.append(d["name"])

    warnings = []
    if repo_info and repo_info.get("type") == "HDD":
        warnings.append("目标盘是机械硬盘（HDD）：模型加载会变慢，生成速度不受影响。可用「热/冷调优」把常用模型回热到 SSD。")
    if total_gb > free_gb:
        warnings.append(f"空间不足：需要 {total_gb} GB，目标盘仅剩 {free_gb} GB。")

    blocks = []
    for d in selected:
        n = d["name"]
        blocks.append(
            f"# {n} ({d['size_gb']} GB)\n"
            f"robocopy \"{src / n}\" \"{dst / n}\" /MOVE /E /COPY:DAT /DCOPY:DAT /XJ /MT:16\n"
            f"mklink /J \"{src / n}\" \"{dst / n}\"   # 迁移后原路径建联接"
        )
    return {
        "src_models": str(src), "repo": str(dst), "strategy": strategy,
        "selected": selected, "total_gb": total_gb,
        "free_gb": free_gb, "enough": total_gb <= free_gb,
        "conflicts": conflicts, "warnings": warnings,
        "cmd_preview": "\n\n".join(blocks),
    }


def re_safe(name: str) -> bool:
    import re
    return bool(re.fullmatch(r"[A-Za-z0-9_\-\. ]{1,64}", name))


def build_keep_plan(src_models: str, repo: str, keep: dict, dirs: list[str]) -> dict:
    """Build a plan for workflow-keep migration.

    keep: result of workflow.make_keep_plan (keep_files, keep_dirs, by_dir...).
    dirs: candidate dirs selected for migration (from scan-path).
    """
    src, dst = Path(src_models), Path(repo)
    keep_dirs = set(keep.get("keep_dirs", []))
    kept_by_dir: dict[str, dict] = {}
    for f in keep.get("keep_files", []):
        kept_by_dir.setdefault(f["dir"], {"files": [], "gb": 0.0})
        kept_by_dir[f["dir"]]["files"].append(f["name"])
        kept_by_dir[f["dir"]]["gb"] += f["size_gb"]

    rows = []
    total_migrate = 0.0
    total_keep = 0.0
    for d in dirs:
        p = src / d
        if not p.exists() or common.is_junction(p):
            continue
        st = common.dir_stats(p)
        kd = kept_by_dir.get(d, {"files": [], "gb": 0.0})
        if d in keep_dirs:
            rows.append({"dir": d, "size_gb": st["size_gb"], "mode": "whole_keep",
                         "keep_files": st["files"], "keep_gb": st["size_gb"], "migrate_gb": 0.0})
            total_keep += st["size_gb"]
        elif kd["files"]:
            mig = max(0.0, round(st["size_gb"] - kd["gb"], 3))
            rows.append({"dir": d, "size_gb": st["size_gb"], "mode": "partial",
                         "keep_files": len(kd["files"]), "keep_gb": round(kd["gb"], 3),
                         "migrate_gb": mig, "keep_names": kd["files"]})
            total_keep += kd["gb"]; total_migrate += mig
        else:
            rows.append({"dir": d, "size_gb": st["size_gb"], "mode": "full",
                         "keep_files": 0, "keep_gb": 0.0, "migrate_gb": st["size_gb"]})
            total_migrate += st["size_gb"]

    dinfo = common.disk_info(dst.drive)
    free = dinfo["free_gb"] if dinfo else 0.0
    warnings = []
    if dinfo:
        dtype = common.physical_disk_type(dst.drive)
        if dtype == "HDD":
            warnings.append("目标盘是机械硬盘（HDD）：未保留的模型加载会变慢。")
    if total_migrate > free:
        warnings.append(f"空间不足：需迁移 {round(total_migrate,1)} GB，目标盘仅剩 {free} GB。")
    if keep.get("unresolved_count", 0):
        warnings.append(f"有 {keep['unresolved_count']} 个模型引用在磁盘上找不到（工作流引用但未下载），不影响迁移。")

    lines = []
    for r in rows:
        if r["mode"] == "whole_keep":
            lines.append(f"# {r['dir']}: 整目录保留在 SSD，不迁移")
        elif r["mode"] == "partial":
            lines.append(f"# {r['dir']}: 保留 {r['keep_files']} 个文件({r['keep_gb']}GB)，其余 {r['migrate_gb']}GB 迁移")
        else:
            lines.append(f"# {r['dir']}: 整体迁移")
    return {
        "src_models": str(src), "repo": str(dst),
        "rows": rows,
        "total_migrate_gb": round(total_migrate, 2),
        "total_keep_gb": round(total_keep, 2),
        "free_gb": free, "enough": total_migrate <= free,
        "warnings": warnings,
        "unresolved": keep.get("missing", []),
        "keep_files": keep.get("keep_files", []),
        "cmd_preview": "\n".join(lines),
    }
