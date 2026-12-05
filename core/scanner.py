"""Environment scan: ComfyUI installs, disks, model dirs, junctions, yaml, ports."""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import common

PORT_SCAN = [8188, 8189, 8190, 8191]


def _yaml_info(comfy_root: str | Path) -> dict:
    root = Path(comfy_root)
    p = root / "extra_model_paths.yaml"
    info = {"exists": p.exists(), "path": str(p), "preview": ""}
    if p.exists():
        try:
            info["preview"] = p.read_text(encoding="utf-8", errors="replace")[:3000]
        except Exception:
            pass
    ex = root / "extra_model_paths.yaml.example"
    info["example_exists"] = ex.exists()
    return info


def _ports() -> dict:
    import subprocess
    out = {}
    try:
        ps = "Get-NetTCPConnection -State Listen -EA SilentlyContinue | Where-Object {$_.LocalPort -in 8188,8189,8190,8191} | Select-Object LocalPort,OwningProcess | ConvertTo-Json -Compress"
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=20)
        raw = r.stdout.strip()
        if raw:
            data = __import__("json").loads(raw)
            if isinstance(data, dict):
                data = [data]
            for d in data:
                out[str(d.get("LocalPort"))] = d.get("OwningProcess")
    except Exception:
        pass
    return out


def _resolve_root(root: Path) -> tuple[Path, bool]:
    """Portable installs put models/custom_nodes under a nested 'ComfyUI' dir.
    Return (effective_root, nested_detected).
    """
    if (root / "models").exists() and (root / "main.py").exists():
        return root, False
    nested = root / "ComfyUI"
    if (nested / "models").exists():
        return nested, True
    return root, False


def scan_install(comfy_root: str) -> dict:
    root_in = Path(comfy_root)
    root, nested = _resolve_root(root_in)
    models = root / "models"
    custom = root / "custom_nodes"
    result = {
        "root": str(root_in),
        "effective_root": str(root),
        "nested": nested,
        "exists": root.exists(),
        "models_path": str(models),
        "models_exists": models.exists(),
        "custom_nodes": 0,
        "disks": [],
        "model_dirs": [],
        "junctions": [],
        "yaml": _yaml_info(root),
        "processes": common.find_comfy_processes(),
        "ports": _ports(),
    }
    if not root.exists():
        return result
    if custom.exists():
        try:
            result["custom_nodes"] = sum(1 for c in custom.iterdir() if c.is_dir() and not c.name.startswith("__"))
        except Exception:
            pass
    if models.exists():
        result["model_dirs"] = common.list_subdirs(models)
        result["junctions"] = [d for d in result["model_dirs"] if d["is_junction"]]

    letters = []
    for p in (root, models):
        m = re.match(r"([A-Za-z]:)", str(p))
        if m and m.group(1).upper() not in letters:
            letters.append(m.group(1).upper())
    for letter in letters:
        info = common.disk_info(letter)
        if info:
            info["type"] = common.physical_disk_type(letter)
            result["disks"].append(info)
    return result


def scan_path(path: str) -> dict:
    """Scan an arbitrary existing directory (used for target repo inspection)."""
    p = Path(path)
    st = common.dir_stats(p)
    return {
        "path": str(p), "exists": p.exists(), "size_gb": st["size_gb"],
        "files": st["files"], "dirs": common.list_subdirs(p) if p.exists() else [],
    }
