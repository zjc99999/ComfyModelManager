"""Phase 2 node registry: scan custom_nodes, compare instances, warn on dependency conflicts.

Read-only scanning. Nothing here installs, upgrades or deletes nodes. The registry
(state/nodes.json) holds metadata only; "import from -old" records the node list
as an unverified asset source, and the panel lets the user mark compatibility
with 0.47.0 one node at a time.

Standard library only.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import common, instances

REGISTRY_PATH = common.STATE_DIR / "nodes.json"
ASSET_SOURCE = "asset-old"  # label for the -old installation (待拆解的资产源)

# PEP 503-ish normalisation: lowercase, collapse runs of [-_.] to a single '-'.
_PKG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SPEC_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[([^\]]*)\])?\s*(.*?)\s*$")
_VERSION_RE = re.compile(r"\d+(?:\.\d+)*")


# --------------------------------------------------------------------------
# registry helpers
# --------------------------------------------------------------------------
def _blank_registry() -> dict:
    return {"version": 1, "created": common.now_str(), "nodes": [], "last_scan": {}}


def load_registry() -> dict:
    d = common.load_json(REGISTRY_PATH, None)
    if not isinstance(d, dict):
        d = _blank_registry()
    d.setdefault("version", 1)
    d.setdefault("nodes", [])
    d.setdefault("last_scan", {})
    return d


def save_registry(d: dict) -> None:
    common.save_json(REGISTRY_PATH, d)


def _resolve_root(root: Path) -> Path:
    """Portable installs keep custom_nodes under a nested 'ComfyUI' folder."""
    if (root / "custom_nodes").exists():
        return root
    nested = root / "ComfyUI"
    if (nested / "custom_nodes").exists():
        return nested
    return root


# --------------------------------------------------------------------------
# metadata extraction
# --------------------------------------------------------------------------
def _git_origin(node_dir: Path) -> str:
    """Read the origin URL from .git/config without spawning git."""
    try:
        git = node_dir / ".git"
        if git.is_dir():
            cfg = git / "config"
        elif git.is_file():  # worktree / submodule: gitdir: <path>
            line = git.read_text(encoding="utf-8", errors="replace").strip()
            if not line.startswith("gitdir:"):
                return ""
            target = Path(line.split(":", 1)[1].strip())
            if not target.is_absolute():
                target = (node_dir / target).resolve()
            cfg = target / "config"
        else:
            return ""
        text = cfg.read_text(encoding="utf-8", errors="replace")
        in_origin = False
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("[") and "remote" in s:
                in_origin = ('"origin"' in s)
            elif in_origin and s.lower().startswith("url") and "=" in s:
                return s.split("=", 1)[1].strip()
        return ""
    except Exception:
        return ""


def _short_commit(node_dir: Path) -> str:
    """Best-effort short HEAD hash from .git/HEAD + refs (no subprocess)."""
    try:
        git = node_dir / ".git"
        if git.is_dir():
            head = (git / "HEAD").read_text(encoding="utf-8", errors="replace").strip()
            if head.startswith("ref:"):
                ref = head.split(":", 1)[1].strip()
                p = git / ref
                if p.exists():
                    return p.read_text(encoding="utf-8", errors="replace").strip()[:8]
            elif head:
                return head[:8]
    except Exception:
        pass
    return ""


def _version_from_pyproject(node_dir: Path) -> str:
    try:
        p = node_dir / "pyproject.toml"
        if not p.exists():
            return ""
        text = p.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^\s*version\s*=\s*['\"]([^'\"]+)['\"]", text, re.M)
        return m.group(1) if m else ""
    except Exception:
        return ""


def parse_requirements(text: str) -> list[str]:
    """Return meaningful requirement lines (comments / markers / -r stripped)."""
    out = []
    for raw in (text or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        # drop environment markers (everything after ';')
        line = line.split(";", 1)[0].strip()
        if _SPEC_RE.match(line):
            out.append(line)
    return out


def _requirements_of(node_dir: Path) -> list[str]:
    reqs: list[str] = []
    p = node_dir / "requirements.txt"
    if p.exists():
        try:
            reqs.extend(parse_requirements(p.read_text(encoding="utf-8", errors="replace")))
        except Exception:
            pass
    # pyproject.toml [project] dependencies = ["pkg>=1", ...]
    try:
        pp = node_dir / "pyproject.toml"
        if pp.exists():
            text = pp.read_text(encoding="utf-8", errors="replace")
            m = re.search(r"dependencies\s*=\s*\[(.*?)\]", text, re.S)
            if m:
                for dep in re.findall(r"['\"]([^'\"]+)['\"]", m.group(1)):
                    dep = dep.split(";", 1)[0].strip()
                    if _SPEC_RE.match(dep) and dep not in reqs:
                        reqs.append(dep)
    except Exception:
        pass
    return reqs


def scan_one(node_dir: Path) -> dict | None:
    """Extract metadata for a single node directory."""
    if not node_dir.is_dir() or node_dir.name.startswith("__") or node_dir.name.startswith("."):
        return None
    return {
        "name": node_dir.name,
        "path": str(node_dir),
        "git": _git_origin(node_dir),
        "commit": _short_commit(node_dir),
        "version": _version_from_pyproject(node_dir),
        "requirements": _requirements_of(node_dir),
        "size_mb": _dir_size_mb(node_dir),
    }


def _dir_size_mb(path: Path) -> float:
    total = 0
    try:
        for f in path.rglob("*"):
            try:
                if f.is_file():
                    total += f.stat().st_size
            except OSError:
                pass
    except Exception:
        pass
    return round(total / 1024**2, 1)


def scan_install(comfy_root: str, source: str, root_label: str,
                 jid: str | None = None) -> dict:
    """Scan an installation's custom_nodes and replace that source in the registry.

    source: registry key (instance id, or 'asset-old' for the -old asset source).
    root_label: human-readable name shown in the panel.
    """
    base = Path(comfy_root)
    common.check_path_safety(base)
    custom = _resolve_root(base) / "custom_nodes"
    if not custom.exists():
        raise common.SafeError(f"custom_nodes 不存在：{custom}")
    dirs = sorted(d for d in custom.iterdir() if d.is_dir())
    common.log(f"node scan start: {source} {custom} ({len(dirs)} dirs)", jid)
    nodes = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for n in ex.map(scan_one, dirs):
            if n:
                n["source"] = source
                n["source_label"] = root_label
                nodes.append(n)
    d = load_registry()
    d["nodes"] = [x for x in d["nodes"] if x.get("source") != source] + nodes
    d["last_scan"][source] = {
        "time": common.now_str(), "root": str(custom),
        "label": root_label, "count": len(nodes),
    }
    save_registry(d)
    common.log(f"node scan done: {source} {len(nodes)} nodes", jid)
    return {"source": source, "count": len(nodes), "nodes": nodes}


# --------------------------------------------------------------------------
# requirement parsing / conflict detection (heuristic, no external deps)
# --------------------------------------------------------------------------
def _norm_pkg(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def _ver_tuple(v: str) -> tuple:
    m = _VERSION_RE.search(v or "")
    if not m:
        return ()
    return tuple(int(x) for x in m.group(0).split("."))


def parse_spec(line: str) -> dict | None:
    """Parse one requirement into {name, op, version}. Bare spec -> op='any'."""
    m = _SPEC_RE.match(line or "")
    if not m:
        return None
    name, rest = m.group(1), (m.group(4) or "").strip()
    if not _PKG_RE.match(name):
        return None
    if not rest:
        return {"name": _norm_pkg(name), "op": "any", "version": "", "raw": line}
    op_match = re.match(r"^(===|==|>=|<=|!=|~=|>|<)\s*([^\s,]+)", rest)
    if not op_match:
        return {"name": _norm_pkg(name), "op": "any", "version": "", "raw": line}
    return {
        "name": _norm_pkg(name),
        "op": op_match.group(1),
        "version": op_match.group(2),
        "raw": line,
    }


def _pair_conflict(a: dict, b: dict) -> str | None:
    """Describe an incompatibility between two specs of the same package."""
    if a["op"] == "any" or b["op"] == "any":
        return None
    av, bv = _ver_tuple(a["version"]), _ver_tuple(b["version"])
    if not av or not bv:
        return None
    if a["op"] == "==" and b["op"] == "==":
        return "版本不一致" if av != bv else None
    if a["op"] == "!=" and b["op"] == "==":
        return "精确版本被排除" if av == bv else None
    if b["op"] == "!=" and a["op"] == "==":
        return "精确版本被排除" if av == bv else None
    lower, upper = None, None
    for spec in (a, b):
        v = _ver_tuple(spec["version"])
        if spec["op"] in (">=", ">"):
            lower = (v, spec["op"])
        elif spec["op"] in ("<=", "<"):
            upper = (v, spec["op"])
    if lower and upper:
        lv, lop = lower
        uv, uop = upper
        if lv > uv or (lv == uv and (lop == ">" or uop == "<")):
            return "下限高于上限"
    return None


def _collect_specs(nodes: list[dict]) -> dict[str, list[dict]]:
    by_pkg: dict[str, list[dict]] = {}
    for n in nodes:
        label = n.get("source_label") or n.get("source") or "?"
        node_name = n.get("name", "?")
        for req in n.get("requirements", []):
            spec = parse_spec(req)
            if not spec:
                continue
            spec["node"] = node_name
            spec["source"] = n.get("source", "")
            spec["label"] = n.get("source_label") or n.get("source", "")
            spec["who"] = f"{label}/{node_name}"
            by_pkg.setdefault(spec["name"], []).append(spec)
    return by_pkg


def find_conflicts(nodes: list[dict]) -> list[dict]:
    """Find pairwise incompatible requirement constraints among distinct nodes."""
    conflicts = []
    by_pkg = _collect_specs(nodes)
    for pkg, specs in sorted(by_pkg.items()):
        seen = set()
        for i, a in enumerate(specs):
            for b in specs[i + 1:]:
                if a["who"] == b["who"]:
                    continue  # same node: not an inter-node conflict
                reason = _pair_conflict(a, b)
                if not reason:
                    continue
                key = (pkg, a["raw"], b["raw"], a["who"], b["who"])
                if key in seen:
                    continue
                seen.add(key)
                conflicts.append({
                    "package": pkg,
                    "reason": reason,
                    "a": {"node": a["node"], "source": a["source"], "spec": a["raw"]},
                    "b": {"node": b["node"], "source": b["source"], "spec": b["raw"]},
                })
    return conflicts


def compare_instances(nodes: list[dict]) -> dict:
    """Group nodes by name across sources: duplicates, uniques, per-source counts."""
    by_name: dict[str, list[dict]] = {}
    for n in nodes:
        by_name.setdefault(n["name"], []).append(n)
    installed = [n for n in nodes if n.get("source") != ASSET_SOURCE]
    installed_by_name: dict[str, list[dict]] = {}
    for n in installed:
        installed_by_name.setdefault(n["name"], []).append(n)
    duplicates = [
        {"name": name, "sources": [x.get("source_label") or x.get("source") for x in entries]}
        for name, entries in sorted(installed_by_name.items()) if len(entries) > 1
    ]
    uniques = [
        {"name": name, "source": (entries[0].get("source_label") or entries[0].get("source", ""))}
        for name, entries in sorted(installed_by_name.items()) if len(entries) == 1
    ]
    per_source: dict[str, int] = {}
    for n in installed:
        key = n.get("source_label") or n.get("source", "?")
        per_source[key] = per_source.get(key, 0) + 1
    return {
        "total": len(nodes),
        "installed_total": len(installed),
        "asset_total": len(nodes) - len(installed),
        "duplicates": duplicates,
        "uniques": uniques,
        "per_source": per_source,
    }


def summary(include_asset: bool = True) -> dict:
    """Full registry view for the panel: nodes, comparison, conflicts, scans."""
    d = load_registry()
    nodes = d["nodes"]
    if not include_asset:
        nodes = [n for n in nodes if n.get("source") != ASSET_SOURCE]
    return {
        "nodes": nodes,
        "compare": compare_instances(nodes),
        "conflicts": find_conflicts(nodes),
        "last_scan": d["last_scan"],
        "instances": [
            {"id": i.get("id"), "name": i.get("name"), "scene": i.get("scene"), "path": i.get("path")}
            for i in instances.list_instances()
        ],
    }


def set_verified(name: str, verified: bool, note: str = "") -> dict:
    d = load_registry()
    hits = [n for n in d["nodes"] if n.get("name") == name]
    if not hits:
        raise common.SafeError(f"节点未登记：{name}")
    for n in hits:
        n["verified"] = bool(verified)
        n["verify_note"] = note.strip()
        n["verified_at"] = common.now_str()
    save_registry(d)
    common.log(f"node verify: {name} -> {verified} {note}")
    return {"name": name, "verified": bool(verified), "updated": len(hits)}


def remove_node(name: str, source: str | None = None) -> dict:
    d = load_registry()
    before = len(d["nodes"])
    d["nodes"] = [
        n for n in d["nodes"]
        if not (n.get("name") == name and (source is None or n.get("source") == source))
    ]
    save_registry(d)
    removed = before - len(d["nodes"])
    if not removed:
        raise common.SafeError(f"节点未登记：{name}")
    common.log(f"node registry entry removed: {name} ({source or 'all'})")
    return {"removed": removed}


def check_requirements(req_text: str, include_asset: bool = False) -> dict:
    """Preview conflicts of a proposed node's requirements against installed nodes.

    This is the decision input for '冲突 → 派生新实例' (ARCHITECTURE §5.1).
    """
    lines = parse_requirements(req_text)
    proposed = [{"name": "待装节点", "source": "proposed", "source_label": "待装节点",
                 "requirements": lines}]
    d = load_registry()
    # Never compare against a previously registered propose entry.
    existing = [n for n in d["nodes"] if (include_asset or n.get("source") != ASSET_SOURCE)
                and n.get("source") != "proposed"]
    all_nodes = existing + proposed
    conflicts = [c for c in find_conflicts(all_nodes)
                 if c["a"]["source"] == "proposed" or c["b"]["source"] == "proposed"]
    return {
        "parsed": [parse_spec(x) for x in lines],
        "conflicts": conflicts,
        "verdict": "冲突" if conflicts else "无冲突",
    }
