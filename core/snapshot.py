"""ComfyUI-Manager snapshot helper: export/restore the custom_nodes list."""
from __future__ import annotations

import shutil
from pathlib import Path

from . import common


def _resolve_root(root: Path) -> Path:
    """Portable installs keep custom_nodes under a nested 'ComfyUI' folder."""
    if (root / "custom_nodes").exists():
        return root
    nested = root / "ComfyUI"
    if (nested / "custom_nodes").exists():
        return nested
    return root


def export(comfy_root: str) -> dict:
    root = _resolve_root(Path(comfy_root))
    custom = root / "custom_nodes"
    if not custom.exists():
        raise common.SafeError(f"custom_nodes 不存在：{custom}")
    entries = []
    for c in sorted(custom.iterdir()):
        if not c.is_dir() or c.name.startswith("__"):
            continue
        gitdir = c / ".git"
        origin = ""
        if gitdir.exists():
            try:
                import subprocess
                r = subprocess.run(["git", "-C", str(c), "remote", "get-url", "origin"], capture_output=True, text=True, timeout=10)
                origin = r.stdout.strip()
            except Exception:
                pass
        entries.append({"name": c.name, "git": origin})
    m = common.load_manifest()
    snaps = m.setdefault("snapshots", [])
    snaps.append({"time": common.now_str(), "root": str(root), "nodes": entries})
    common.save_manifest(m)
    return {"time": snaps[-1]["time"], "count": len(entries), "nodes": entries}


def list_snapshots() -> list[dict]:
    m = common.load_manifest()
    return m.get("snapshots", [])


def restore(index: int, jid: str | None = None) -> dict:
    m = common.load_manifest()
    snaps = m.get("snapshots", [])
    if index < 0 or index >= len(snaps):
        raise common.SafeError(f"快照索引无效：{index}")
    snap = snaps[index]
    root = Path(snap["root"])
    report = []
    for n in snap.get("nodes", []):
        p = root / "custom_nodes" / n["name"]
        if p.exists():
            if n.get("git"):
                try:
                    import subprocess
                    subprocess.run(["git", "-C", str(p), "pull", "--ff-only"], capture_output=True, text=True, timeout=60)
                    report.append(f"updated {n['name']}")
                except Exception:
                    report.append(f"update-failed {n['name']}")
            else:
                report.append(f"present {n['name']}")
        else:
            report.append(f"MISSING {n['name']} ({n.get('git', 'local')})")
    return {"snapshot": snap["time"], "report": report}
