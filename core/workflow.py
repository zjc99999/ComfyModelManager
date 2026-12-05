"""Workflow-based keep planning.

Scans ComfyUI workflow JSONs, extracts model dependencies (filenames or paths
referenced by node widgets), maps them onto real files under models/, and
produces a "keep on SSD" plan. Read-only until a plan is executed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import common

MODEL_EXTS = (".safetensors", ".gguf", ".bin", ".ckpt", ".pth", ".pt", ".onnx")
# strings that look like model files but are almost never real model assets
IGNORE_NAMES = {"default", "auto", "none", "true", "false", "bf16", "fp16", "fp32", "int8"}


def _walk_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _walk_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_strings(v)


def scan_workflows(comfy_root: str) -> dict:
    """List workflow JSON files, grouped by directory (use / 01 / all / api)."""
    rp = Path(comfy_root)
    if (rp / "user" / "default" / "workflows").exists():
        base = rp / "user" / "default" / "workflows"
    elif (rp / "ComfyUI" / "user" / "default" / "workflows").exists():
        base = rp / "ComfyUI" / "user" / "default" / "workflows"
    else:
        base = rp / "user" / "default" / "workflows"
    out = []
    if base.exists():
        for f in base.rglob("*.json"):
            rel = f.relative_to(base)
            group = rel.parts[0] if len(rel.parts) > 1 else "root"
            out.append({
                "path": str(f), "name": f.name, "group": group,
                "rel": str(rel.as_posix()), "size_kb": round(f.stat().st_size / 1024, 1),
            })
    out.sort(key=lambda x: (x["group"] != "use", x["group"], x["name"]))
    groups = {}
    for w in out:
        groups.setdefault(w["group"], []).append(w)
    return {"base": str(base), "workflows": out, "groups": groups, "count": len(out)}


def parse_deps(wf_path: str) -> dict:
    """Extract model references from a workflow JSON.

    Returns:
      files: list of model filenames referenced (basename, with extension)
      dirs: list of model directory references (from absolute paths under models/)
      raw: the matched raw strings (for transparency / debugging)
    """
    p = Path(wf_path)
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig", errors="replace"))
    except Exception as e:
        return {"files": [], "dirs": [], "raw": [], "error": str(e)}

    files, dirs, raw = [], [], []
    seen = set()
    for s in _walk_strings(data):
        s = s.strip()
        if not s:
            continue
        # absolute path pointing into a models/ directory
        if re.match(r"^[A-Za-z]:[\\/]", s) and re.search(r"models[\\/]", s, re.I):
            parts = re.split(r"models[\\/]", s, flags=re.I)
            rel = parts[-1].strip("\\/")
            if rel:
                first = rel.split("\\")[0].split("/")[0]
                if first and first.lower() not in seen:
                    seen.add(first.lower()); dirs.append(first)
                    raw.append(s)
            continue
        # model filename (has a known extension)
        low = s.lower()
        if low.endswith(MODEL_EXTS):
            name = s.replace("/", "\\").split("\\")[-1]
            if name and name.lower() not in IGNORE_NAMES and name.lower() not in seen:
                seen.add(name.lower()); files.append(name); raw.append(s)
    return {"files": files, "dirs": dirs, "raw": raw}


def build_index(models_path: str) -> dict:
    """Map model basename -> [relative paths under models], and dir names."""
    mp = Path(models_path)
    index: dict[str, list[str]] = {}
    dirs = set()
    if mp.exists():
        for f in mp.rglob("*"):
            if f.is_file():
                rel = f.relative_to(mp).as_posix()
                index.setdefault(f.name.lower(), []).append(rel)
                dirs.add(rel.split("/")[0])
    return {"files": index, "dirs": sorted(dirs)}


def make_keep_plan(comfy_root: str, models_path: str, wf_paths: list[str]) -> dict:
    """Resolve selected workflows' dependencies into concrete local files."""
    deps_all = []
    keep_files: dict[str, dict] = {}   # normalized absolute path -> info
    keep_dirs: set[str] = set()
    missing: list[dict] = []
    for wf in wf_paths:
        d = parse_deps(wf)
        deps_all.append({"workflow": wf, "name": Path(wf).name, **d})
        for dn in d["dirs"]:
            keep_dirs.add(dn)

    idx = build_index(models_path)
    mp = Path(models_path)
    for entry in deps_all:
        for fname in entry["files"]:
            rels = idx["files"].get(fname.lower(), [])
            if not rels:
                missing.append({"workflow": entry["name"], "file": fname})
                continue
            for rel in rels:  # all copies with same name (may be in several dirs)
                fp = mp / rel
                if fp.exists():
                    st = fp.stat()
                    keep_files[common.norm(fp)] = {
                        "path": str(fp), "dir": rel.split("/")[0],
                        "name": fp.name, "size_gb": round(st.st_size / 1024**3, 3),
                        "rel": rel,
                    }

    kf = list(keep_files.values())
    total = round(sum(x["size_gb"] for x in kf), 2)
    by_dir: dict[str, dict] = {}
    for x in kf:
        by_dir.setdefault(x["dir"], {"keep": 0, "keep_gb": 0.0})
        by_dir[x["dir"]]["keep"] += 1
        by_dir[x["dir"]]["keep_gb"] += x["size_gb"]
    for dn in keep_dirs:
        by_dir.setdefault(dn, {"keep": 0, "keep_gb": 0.0})
        by_dir[dn]["whole_dir"] = True

    # disk space of source drive for the "keep occupies SSD" warning
    dinfo = common.disk_info(mp.drive) if mp.drive else None
    return {
        "workflows": deps_all,
        "keep_files": sorted(kf, key=lambda x: -x["size_gb"]),
        "keep_dirs": sorted(keep_dirs),
        "missing": missing,
        "keep_total_gb": total,
        "by_dir": by_dir,
        "src_drive": mp.drive,
        "src_free_gb": dinfo["free_gb"] if dinfo else None,
        "unresolved_count": len(missing),
    }
