r"""Phase 4 · D-drive SSD shared pool (ARCHITECTURE.md §4.2).

A cross-instance SSD cache of hot models. E:\AIStore\ComfyModels stays the
authoritative full copy; models are promoted (copy2, never move) into the SSD
pool on demand, and any instance can mount the pool via an ``ssd_pool`` section
in its extra_model_paths.yaml. A hard capacity ceiling (default 150 GB) blocks
promotion when full.

Standard library only. Pool inventory is tracked in state/ssd_pool.json;
mounting only touches an instance's extra_model_paths.yaml.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from . import common, instances, executor

POOL_STATE_PATH = common.STATE_DIR / "ssd_pool.json"
POOL_SECTION = "ssd_pool"
# A relative model path is <category>/<optional subfolders>/<file>.
_SAFE_SEGMENT = re.compile(r"^[^\s\\/]+$")


# --------------------------------------------------------------------------
# config helpers
# --------------------------------------------------------------------------
def pool_config() -> dict:
    c = instances.setup_config()
    return {
        "pool": str(c.get("ssd_pool", "")).strip(),
        "repo": str(c.get("ssd_repo", "")).strip() or str(c.get("shared_repo", "")).strip(),
        "limit_gb": int(c.get("ssd_pool_limit_gb", 150)),
    }


def _pool_path() -> Path:
    p = pool_config()["pool"]
    if not p:
        raise common.SafeError("尚未配置 SSD 共享池路径（请在「⓪ 初始化」里设置）")
    return Path(p)


def _safe_rel(rel: str) -> Path:
    """Validate a repo-relative model path; reject traversal / absolute paths."""
    rel = (rel or "").strip().replace("\\", "/").strip("/")
    if not rel:
        raise common.SafeError("模型相对路径为空")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." or not _SAFE_SEGMENT.match(p) for p in parts):
        raise common.SafeError(f"非法的模型相对路径：{rel}")
    if parts[0] not in common.YAML_MAP:
        raise common.SafeError(f"未知的模型类别（需在 YAML_MAP 中）：{parts[0]}")
    return Path(*parts)


# --------------------------------------------------------------------------
# persistent inventory
# --------------------------------------------------------------------------
def _blank_state() -> dict:
    return {"version": 1, "promoted": []}


def load_state() -> dict:
    if not POOL_STATE_PATH.exists():
        return _blank_state()
    try:
        d = common.load_json(POOL_STATE_PATH, _blank_state())
        if not isinstance(d, dict) or not isinstance(d.get("promoted"), list):
            return _blank_state()
        return d
    except Exception:
        return _blank_state()


def save_state(d: dict) -> None:
    common.save_json(POOL_STATE_PATH, d)


# --------------------------------------------------------------------------
# views
# --------------------------------------------------------------------------
def status() -> dict:
    """Pool inventory + capacity usage (read-only)."""
    cfg = pool_config()
    pool = Path(cfg["pool"]) if cfg["pool"] else None
    st = common.dir_stats(pool) if pool and pool.exists() else {"size_gb": 0.0, "files": 0, "exists": False}
    used = st["size_gb"]
    limit = cfg["limit_gb"]
    promoted = load_state().get("promoted", [])
    rows = []
    for e in promoted:
        p = (pool / e["rel"]) if pool else Path(e["rel"])
        rows.append({
            "rel": e.get("rel", ""),
            "size_gb": round(p.stat().st_size / 1024**3, 3) if p.is_file() else e.get("size_gb", 0),
            "time": e.get("time", ""),
            "exists": p.is_file(),
        })
    return {
        "pool": cfg["pool"],
        "repo": cfg["repo"],
        "exists": st["exists"],
        "used_gb": used,
        "limit_gb": limit,
        "free_gb": round(max(0.0, limit - used), 3),
        "pct": round(used / limit * 100, 1) if limit else 0.0,
        "files": st["files"],
        "promoted": rows,
        "mounted_instances": mounted_instances(),
    }


def list_candidates(category: str = "") -> dict:
    """List models in the source repo available for promotion (read-only)."""
    cfg = pool_config()
    repo = Path(cfg["repo"]) if cfg["repo"] else None
    if not repo or not repo.exists():
        return {"repo": cfg["repo"], "models": [], "error": "源仓库不存在或未配置"}
    promoted = {e.get("rel", "") for e in load_state().get("promoted", [])}
    cats = [category] if category else [k for k in common.YAML_MAP if k != "custom_nodes"]
    models = []
    for cat in cats:
        base = repo / cat
        if not base.is_dir():
            continue
        for f in base.rglob("*"):
            if not f.is_file():
                continue
            rel = f.relative_to(repo).as_posix()
            models.append({
                "rel": rel,
                "name": f.name,
                "category": cat,
                "size_gb": round(f.stat().st_size / 1024**3, 3),
                "in_pool": rel in promoted,
            })
    models.sort(key=lambda x: -x["size_gb"])
    return {"repo": cfg["repo"], "models": models}


def mounted_instances() -> list[str]:
    """IDs of instances whose yaml currently has an ssd_pool section."""
    out = []
    for rec in instances.list_instances():
        root = instances.resolve_root(rec["path"])
        yf = root / "extra_model_paths.yaml"
        if not yf.exists():
            continue
        try:
            text = yf.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if any(k == POOL_SECTION for k, _ in executor._yaml_sections(text)):
            out.append(rec["id"])
    return out


# --------------------------------------------------------------------------
# promote / demote
# --------------------------------------------------------------------------
def promote(rel: str, jid: str | None = None) -> dict:
    """Copy one model from the source repo into the SSD pool (never deletes E)."""
    jid = jid or "manual"
    cfg = pool_config()
    pool = _pool_path()
    repo = Path(cfg["repo"])
    rp = _safe_rel(rel)
    src = repo / rp
    dst = pool / rp
    if not src.is_file():
        raise common.SafeError(f"源仓库中找不到模型：{src}")
    if dst.exists():
        raise common.SafeError(f"SSD 池中已存在：{dst}")
    size = src.stat().st_size
    used = common.dir_stats(pool)["size_gb"] if pool.exists() else 0.0
    limit = cfg["limit_gb"]
    if used + size / 1024**3 > limit:
        raise common.SafeError(
            f"SSD 池容量不足：已用 {used:.1f} GB + 本文件 {size/1024**3:.1f} GB "
            f"超过上限 {limit} GB，请先卸载部分模型"
        )
    common.log(f"ssd pool promote: {src} -> {dst} ({size/1024**3:.2f} GB)", jid)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    st = load_state()
    st["promoted"] = [e for e in st["promoted"] if e.get("rel") != rp.as_posix()]
    st["promoted"].append({
        "rel": rp.as_posix(),
        "size_gb": round(size / 1024**3, 3),
        "src": str(src),
        "time": common.now_str(),
    })
    save_state(st)
    common.log(f"ssd pool promoted ok: {rp.as_posix()}", jid)
    return {"rel": rp.as_posix(), "size_gb": round(size / 1024**3, 3),
            "dst": str(dst), "used_gb": round(used + size / 1024**3, 3)}


def demote(rel: str, jid: str | None = None) -> dict:
    """Remove one model from the SSD pool. E source copy is untouched."""
    jid = jid or "manual"
    pool = _pool_path()
    rp = _safe_rel(rel)
    dst = pool / rp
    if not dst.is_file():
        raise common.SafeError(f"SSD 池中没有该模型：{dst}")
    common.log(f"ssd pool demote: {dst}", jid)
    dst.unlink()
    # prune empty parent folders up to pool root
    cur = dst.parent
    while cur != pool and cur.is_dir():
        try:
            cur.rmdir()
        except OSError:
            break
        cur = cur.parent
    st = load_state()
    st["promoted"] = [e for e in st["promoted"] if e.get("rel") != rp.as_posix()]
    save_state(st)
    common.log(f"ssd pool demoted ok: {rp.as_posix()}", jid)
    return {"rel": rp.as_posix(), "removed": str(dst)}


# --------------------------------------------------------------------------
# mount / unmount on an instance
# --------------------------------------------------------------------------
def _instance_yaml(iid: str) -> tuple[Path, str]:
    rec = instances.get_instance(iid)
    if rec is None:
        raise common.SafeError(f"实例不存在：{iid}")
    root = instances.resolve_root(rec["path"])
    yf = root / "extra_model_paths.yaml"
    if not yf.exists():
        raise common.SafeError(f"实例尚无 extra_model_paths.yaml：{yf}（请先执行『④配置』或挂载仓库）")
    return yf, yf.read_text(encoding="utf-8", errors="replace")


def mount(iid: str, jid: str | None = None) -> dict:
    """Add an ssd_pool section to an instance's yaml, ordered AFTER shared_repo
    so ComfyUI's insert(0) gives the SSD copy priority (ARCHITECTURE §4.2.4)."""
    jid = jid or "manual"
    cfg = pool_config()
    pool = _pool_path()
    if not pool.exists():
        raise common.SafeError(f"SSD 池目录不存在：{pool}（请先升温至少一个模型）")
    yf, text = _instance_yaml(iid)
    sections = [(k, v) for k, v in executor._yaml_sections(text) if k != POOL_SECTION]
    section = [f"{POOL_SECTION}:", f"    base_path: {pool}", "    is_default: true"]
    for key in common.YAML_MAP:
        if key == "custom_nodes":
            continue
        if (pool / key).is_dir():
            section.append(f"    {key}: {key}")
    if len(section) <= 3:
        raise common.SafeError("SSD 池中还没有可挂载的模型类别，请先升温模型")
    # append at end -> loaded last -> insert(0) -> SSD wins
    sections.append((POOL_SECTION, section))
    out = []
    for _, lines in sections:
        while lines and lines[-1].strip() == "":
            lines.pop()
        out.extend(lines)
        out.append("")
    backup = str(yf) + ".bak"
    shutil.copy2(yf, backup)
    yf.write_text("\n".join(out), encoding="utf-8")
    common.log(f"ssd pool mounted in instance {iid}: {yf}", jid)
    return {"instance": iid, "yaml": str(yf), "backup": backup, "categories": len(section) - 3}


def unmount(iid: str, jid: str | None = None) -> dict:
    """Remove the ssd_pool section from an instance's yaml."""
    jid = jid or "manual"
    yf, text = _instance_yaml(iid)
    sections = executor._yaml_sections(text)
    if not any(k == POOL_SECTION for k, _ in sections):
        return {"instance": iid, "yaml": str(yf), "removed": False}
    sections = [(k, v) for k, v in sections if k != POOL_SECTION]
    out = []
    for _, lines in sections:
        while lines and lines[-1].strip() == "":
            lines.pop()
        out.extend(lines)
        out.append("")
    backup = str(yf) + ".bak"
    shutil.copy2(yf, backup)
    yf.write_text("\n".join(out), encoding="utf-8")
    common.log(f"ssd pool unmounted from instance {iid}: {yf}", jid)
    return {"instance": iid, "yaml": str(yf), "backup": backup, "removed": True}
