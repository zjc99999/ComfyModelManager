"""Multi-instance registry and launcher for ComfyModelManager.

Phase 1 of ARCHITECTURE.md: create lightweight ComfyUI instances, manage
ports / start / stop, and inject two classes of proxy (download + api) with
"global default + per-instance override" semantics.

Standard library only. All state lives in state/instances.json; no daemon.
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import stat
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import common, executor

REGISTRY_PATH = common.STATE_DIR / "instances.json"

# Clean 0.47.0 portable used as the clone source (the current default install).
CLONE_SOURCE = Path("D:/Ai/ComfyUI_windows_portable")
# Instances are laid out under D:\Ai\00-ComfyUI-Instance\ComfyUI-<scene>
# (ARCHITECTURE §4.3 / v0.4). Overridable via the "⓪ 初始化" panel.
INSTANCE_PARENT = Path("D:/Ai/00-ComfyUI-Instance")
INSTANCE_PREFIX = "ComfyUI-"
DEFAULT_PORT_START = 8188
DEFAULT_PORT_END = 8200
DEFAULT_REPO = "E:/AIStore/ComfyModels"
DEFAULT_DOWNLOAD_PROXY = "http://127.0.0.1:3067"
# Launch flags carried over from the base portable's run_nvidia_gpu.bat. Applied
# to both the UI launch path and the generated per-port bat of new instances.
DEFAULT_LAUNCH_ARGS = "--windows-standalone-build --enable-manager --enable-manager-legacy-ui"
LOG_SUBDIR = common.LOG_DIR / "instances"

# NTFS hard-link sharing: site-packages (5.32 GB, incl. torch 3.95 GB) barely
# changes with workflows / nodes, so new instances hard-link these files to the
# clean base instead of copying them (physical cost ~0.17 GB/instance).
# Hard links require the same volume; all instances and the base live on D:.
# The effective path is derived from setup_config() via _shared_site_packages().

# Scene name: letters / digits / Chinese / underscore / hyphen only.
_SCENE_RE = re.compile(r"^[\w\u4e00-\u9fff\-]+$")

# Items under the portable's ComfyUI/ root that belong to the *instance*, not
# to ComfyUI core. An upgrade syncs core files from the base but never touches
# these (custom nodes, models, workflows, user data, generated yaml, git data).
UPGRADE_PRESERVE = {
    "custom_nodes", "models", "input", "output", "user", "temp", "workflows",
    "alembic_db", "logs", ".git",
}
_VERSION_RE = re.compile(r'__version__\s*=\s*["\']([^"\']+)["\']')

# Default setup values. All are overridable via the "① 初始化" panel, which
# stores them in state/config.json (common.get_config / set_config).
SETUP_DEFAULTS = {
    "instance_parent": str(INSTANCE_PARENT),
    "clone_source": str(CLONE_SOURCE),
    "shared_repo": DEFAULT_REPO,
    "port_start": DEFAULT_PORT_START,
    "port_end": DEFAULT_PORT_END,
    "download_proxy": DEFAULT_DOWNLOAD_PROXY,
    "api_proxy": "",
    "launch_args": DEFAULT_LAUNCH_ARGS,
    # Phase 4 · D-drive SSD shared pool (ARCHITECTURE §4.2).
    "ssd_pool": "D:/AIStore/ComfyModels",
    # Source pool to promote hot models from; empty = use shared_repo (E).
    "ssd_repo": "",
    # Hard capacity ceiling for the SSD pool in GB.
    "ssd_pool_limit_gb": 150,
}
SETUP_KEYS = tuple(SETUP_DEFAULTS)


def setup_config() -> dict:
    """Merge persisted setup values over defaults (never raises on bad JSON)."""
    try:
        saved = common.get_config() or {}
    except Exception:
        saved = {}
    out = dict(SETUP_DEFAULTS)
    setup = saved.get("setup") if isinstance(saved, dict) else None
    if isinstance(setup, dict):
        for k in SETUP_KEYS:
            if k in setup and setup[k] not in (None, ""):
                out[k] = setup[k]
    return out


def save_setup(values: dict) -> dict:
    """Validate and persist setup values; returns the effective merged config."""
    cfg = setup_config()
    for k in SETUP_KEYS:
        if k in values and values[k] not in (None, ""):
            cfg[k] = values[k]
    # Validate critical values.
    for key in ("instance_parent", "clone_source", "shared_repo"):
        p = Path(str(cfg[key]))
        if not p.is_absolute() or len(p.parts) < 2:
            raise common.SafeError(f"{key} 必须是绝对路径：{cfg[key]}")
    # Phase 4: SSD pool path must be absolute when set; ssd_repo (hot source)
    # is optional — empty means "use shared_repo".
    sp = str(cfg.get("ssd_pool", "")).strip()
    if sp:
        p = Path(sp)
        if not p.is_absolute() or len(p.parts) < 2:
            raise common.SafeError(f"ssd_pool 必须是绝对路径：{sp}")
    sr = str(cfg.get("ssd_repo", "")).strip()
    if sr:
        p = Path(sr)
        if not p.is_absolute() or len(p.parts) < 2:
            raise common.SafeError(f"ssd_repo 必须是绝对路径：{sr}")
    for key in ("port_start", "port_end"):
        try:
            cfg[key] = int(cfg[key])
        except (ValueError, TypeError):
            raise common.SafeError(f"{key} 必须是整数端口")
    if not (1 <= cfg["port_start"] <= cfg["port_end"] <= 65535):
        raise common.SafeError("端口范围无效（需 1 ≤ 起始 ≤ 结束 ≤ 65535）")
    try:
        cfg["ssd_pool_limit_gb"] = int(cfg["ssd_pool_limit_gb"])
    except (ValueError, TypeError):
        raise common.SafeError("ssd_pool_limit_gb 必须是整数（GB）")
    if cfg["ssd_pool_limit_gb"] < 1:
        raise common.SafeError("ssd_pool_limit_gb 必须 ≥ 1 GB")
    # Persist under a "setup" key so it coexists with any other config uses.
    full = common.get_config() or {}
    if not isinstance(full, dict):
        full = {}
    full["setup"] = {k: cfg[k] for k in SETUP_KEYS}
    common.set_config(full)
    common.log(f"setup saved: {full['setup']}")
    return dict(cfg)


def _setup_path(key: str) -> Path:
    return Path(str(setup_config()[key]))


def _shared_site_packages() -> Path:
    return _setup_path("clone_source") / "python_embeded" / "Lib" / "site-packages"


# --------------------------------------------------------------------------
# registry
# --------------------------------------------------------------------------
def _blank_registry() -> dict:
    return {
        "version": 1,
        "created": common.now_str(),
        "defaults": {
            "download_proxy": str(setup_config().get("download_proxy", DEFAULT_DOWNLOAD_PROXY)),
            "api_proxy": str(setup_config().get("api_proxy", "")),
        },
        "instances": [],
    }


def ensure_registry() -> dict:
    """Load the registry, creating it (with the default instance) on first use."""
    d = common.load_json(REGISTRY_PATH, None)
    if not isinstance(d, dict):
        d = _blank_registry()
        # Register the currently installed clean 0.47.0 as the default instance
        # so it can be started / stopped / configured from the launcher.
        cfg = setup_config()
        d["instances"].append({
            "id": "inst-default",
            "name": INSTANCE_PREFIX + "windows_portable",
            "scene": "默认",
            "path": str(cfg["clone_source"]),
            "port": int(cfg["port_start"]),
            "repo": str(cfg["shared_repo"]),
            "proxy": {"download_proxy": "", "api_proxy": ""},
            "pid": None,
            "started_at": "",
            "created_at": common.now_str(),
            "note": "默认实例（当前新装 0.47.0）",
        })
        save_registry(d)
    d.setdefault("defaults", {"download_proxy": str(setup_config()["download_proxy"]), "api_proxy": str(setup_config()["api_proxy"])})
    d.setdefault("instances", [])
    return d


def save_registry(d: dict) -> None:
    common.save_json(REGISTRY_PATH, d)


def _find(recs: list[dict], iid: str) -> dict | None:
    return next((r for r in recs if r.get("id") == iid), None)


def get_instance(iid: str) -> dict | None:
    return _find(ensure_registry()["instances"], iid)


def update_instance(iid: str, patch: dict, jid: str | None = None) -> dict:
    d = ensure_registry()
    rec = _find(d["instances"], iid)
    if rec is None:
        raise common.SafeError(f"实例不存在：{iid}")
    allowed = {"name", "scene", "port", "repo", "proxy", "note"}
    for k, v in patch.items():
        if k in allowed:
            rec[k] = v
    save_registry(d)
    common.log(f"instance updated: {iid} {patch}", jid)
    return rec


def remove_instance(iid: str, jid: str | None = None) -> dict:
    """Remove an instance from the registry only; never touches its directory."""
    d = ensure_registry()
    rec = _find(d["instances"], iid)
    if rec is None:
        raise common.SafeError(f"实例不存在：{iid}")
    if rec.get("pid") and _pid_alive(int(rec["pid"])):
        raise common.SafeError("实例正在运行，请先停止再移除")
    d["instances"] = [r for r in d["instances"] if r.get("id") != iid]
    save_registry(d)
    common.log(f"instance removed (registry only): {iid}", jid)
    return {"removed": iid}


def set_proxy_defaults(download_proxy: str, api_proxy: str, jid: str | None = None) -> dict:
    d = ensure_registry()
    d["defaults"]["download_proxy"] = (download_proxy or "").strip()
    d["defaults"]["api_proxy"] = (api_proxy or "").strip()
    save_registry(d)
    common.log(f"proxy defaults set: dl={d['defaults']['download_proxy']!r} api={d['defaults']['api_proxy']!r}", jid)
    return dict(d["defaults"])


def effective_proxy(rec: dict) -> dict:
    """Resolve per-instance override over global defaults."""
    d = ensure_registry()
    defaults = d["defaults"]
    ov = rec.get("proxy") or {}

    def pick(key: str) -> tuple[str, str]:
        v = ov.get(key, "")
        if v:
            return str(v), "instance"
        return str(defaults.get(key, "") or ""), "default"

    dl, dl_src = pick("download_proxy")
    api, api_src = pick("api_proxy")
    return {
        "download_proxy": dl,
        "download_proxy_source": dl_src,
        "api_proxy": api,
        "api_proxy_source": api_src,
    }


# --------------------------------------------------------------------------
# runtime helpers
# --------------------------------------------------------------------------
def _pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"],
                             capture_output=True, text=True, timeout=10)
        return str(pid) in (out.stdout or "")
    except Exception:
        return False


def port_in_use(port: int) -> bool:
    """True if something is listening on 127.0.0.1:<port>."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.4)
    try:
        return s.connect_ex(("127.0.0.1", int(port))) == 0
    finally:
        s.close()


def alloc_port(used: set[int] | None = None) -> int:
    used = used or set()
    cfg = setup_config()
    lo, hi = int(cfg["port_start"]), int(cfg["port_end"])
    for p in range(lo, hi + 1):
        if p in used or port_in_use(p):
            continue
        return p
    raise common.SafeError(f"{lo}–{hi} 无可用端口")


def resolve_root(path: str | Path) -> Path:
    """Resolve portable installs (models/ and main.py live in nested ComfyUI/)."""
    p = Path(path)
    if not (p / "models").exists() and (p / "ComfyUI" / "models").exists():
        return p / "ComfyUI"
    return p


def _validate_scene(scene: str) -> str:
    scene = (scene or "").strip()
    if not scene or not _SCENE_RE.fullmatch(scene):
        raise common.SafeError("场景名只允许字母、数字、中文、下划线和短横")
    if len(scene) > 40:
        raise common.SafeError("场景名过长（最多 40 字符）")
    return scene


# --------------------------------------------------------------------------
# registry views
# --------------------------------------------------------------------------
def list_instances() -> list[dict]:
    d = ensure_registry()
    out = []
    for rec in d["instances"]:
        item = dict(rec)
        pid = int(rec.get("pid") or 0)
        running = _pid_alive(pid)
        item["running"] = running
        item["port_open"] = port_in_use(int(rec.get("port") or 0))
        item["effective_proxy"] = effective_proxy(rec)
        out.append(item)
    return out


def instance_status(iid: str) -> dict:
    rec = get_instance(iid)
    if rec is None:
        raise common.SafeError(f"实例不存在：{iid}")
    pid = int(rec.get("pid") or 0)
    running = _pid_alive(pid)
    port = int(rec.get("port") or 0)
    return {
        "id": iid,
        "running": running,
        "pid": pid if running else None,
        "port": port,
        "port_open": port_in_use(port),
        "started_at": rec.get("started_at", ""),
        "log": str(LOG_SUBDIR / f"{iid}.log"),
    }


# --------------------------------------------------------------------------
# create / configure
# --------------------------------------------------------------------------
def _clone_with_hardlinks(src: Path, dst: Path, jid: str | None = None) -> dict:
    """Copy the portable skeleton, hard-linking site-packages files.

    Returns stats: {copied, linked, shared_bytes, dirs}. Files under
    site-packages files are hard-linked to the base (zero-copy, same volume);
    everything else (user data, custom_nodes, yaml, Python exe/stdlib) is
    copied normally so instances stay independent.
    """
    shared_sp = _shared_site_packages()
    if not shared_sp.exists():
        raise common.SafeError(f"共享基准不存在：{shared_sp}")
    shared_root = shared_sp.resolve()
    if os.stat(src).st_dev != os.stat(shared_root).st_dev:
        raise common.SafeError("克隆源与共享基准不在同一卷，无法硬链接")

    # Collect the work list while creating directories, then create hard links
    # in parallel (NTFS link creation is metadata-bound; 16 workers ~4x faster
    # on the 64k-file site-packages). Copy fallbacks are also in the pool.
    jobs: list[tuple[Path, Path, bool]] = []  # (source, target, is_shared)
    dirs = 0
    for root, dirnames, filenames in os.walk(src):
        rel = Path(root).relative_to(src)
        target_dir = dst / rel
        target_dir.mkdir(parents=True, exist_ok=True)
        dirs += 1
        try:
            r = Path(root).resolve()
            is_shared = (r == shared_root or shared_root in r.parents)
        except Exception:
            is_shared = False
        for fn in filenames:
            jobs.append((Path(root) / fn, target_dir / fn, is_shared))

    copied = linked = 0
    shared_bytes = 0

    def _link(job: tuple[Path, Path, bool]) -> str:
        s, t, is_shared = job
        if is_shared:
            try:
                os.link(s, t)
                return "linked"
            except OSError:
                pass  # FS without hardlink support: fall back to copy2.
        shutil.copy2(s, t)
        return "copied"

    futures = []
    with ThreadPoolExecutor(max_workers=16) as pool:
        for job in jobs:
            futures.append(pool.submit(_link, job))
        for job, future in zip(jobs, futures):
            if future.result() == "linked":
                linked += 1
                shared_bytes += job[0].stat().st_size
            else:
                copied += 1

    stats = {"copied": copied, "linked": linked, "shared_bytes": shared_bytes,
             "dirs": dirs}
    common.log(f"clone: copied={copied} hardlinked={linked} "
               f"shared={shared_bytes / (1024**3):.2f}GB", jid)
    return stats


def create_instance(scene: str, port: int | None = None, repo: str | None = None,
                    jid: str | None = None) -> dict:
    """Clone the clean 0.47.0 portable, generate yaml + bat, register it."""
    jid = jid or "manual"
    cfg = setup_config()
    scene = _validate_scene(scene)
    name = INSTANCE_PREFIX + scene
    parent = _setup_path("instance_parent")
    dst = parent / name
    if dst.exists():
        raise common.SafeError(f"实例目录已存在，拒绝覆盖：{dst}")
    clone_source = _setup_path("clone_source")
    if not clone_source.exists():
        raise common.SafeError(f"克隆源不存在：{clone_source}")
    common.check_path_safety(str(dst))
    repo = repo or str(cfg["shared_repo"])
    repo_path = Path(repo)
    if not repo_path.exists():
        raise common.SafeError(f"共享仓库不存在：{repo}")

    d = ensure_registry()
    used = {int(r.get("port") or 0) for r in d["instances"]}
    port = int(port) if port else alloc_port(used)
    if port in used:
        raise common.SafeError(f"端口 {port} 已被其它实例占用")
    if port_in_use(port):
        raise common.SafeError(f"端口 {port} 已被本机进程占用")

    common.log(f"create instance {name} -> {dst} port={port} repo={repo}", jid)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        clone_stats = _clone_with_hardlinks(clone_source, dst, jid)
        # yaml / custom-dir junctions / per-port bat, reusing configure().
        cfg = executor.configure(str(dst), str(repo_path), port=port, jid=jid)
    except Exception:
        # Roll back any partial clone so a retry starts clean. rmtree only
        # unlinks instance files; hard-linked base files keep their inode.
        shutil.rmtree(dst, ignore_errors=True)
        raise

    rec = {
        "id": f"inst-{uuid.uuid4().hex[:8]}",
        "name": name,
        "scene": scene,
        "path": str(dst),
        "port": port,
        "repo": str(repo_path),
        "proxy": {"download_proxy": "", "api_proxy": ""},
        "pid": None,
        "started_at": "",
        "created_at": common.now_str(),
        "note": "",
    }
    d["instances"].append(rec)
    save_registry(d)
    common.log(f"instance created: {rec['id']} ({name})", jid)
    return {**rec, "config": cfg, "clone": clone_stats}


def mount_repo(iid: str, repo: str | None = None, jid: str | None = None) -> dict:
    """(Re)write an instance's extra_model_paths.yaml against the shared repo."""
    rec = get_instance(iid)
    if rec is None:
        raise common.SafeError(f"实例不存在：{iid}")
    repo = repo or rec.get("repo") or str(setup_config()["shared_repo"])
    cfg = executor.configure(rec["path"], repo, port=int(rec.get("port") or 8188), jid=jid)
    if repo != rec.get("repo"):
        update_instance(iid, {"repo": repo}, jid)
    return cfg


# --------------------------------------------------------------------------
# upgrade from the base clone source
# --------------------------------------------------------------------------
def _read_core_version(root: Path) -> str:
    """Read ComfyUI's __version__ from comfyui_version.py (best effort)."""
    for rel in ("ComfyUI/comfyui_version.py", "comfyui_version.py"):
        p = root / rel
        if p.exists():
            try:
                m = _VERSION_RE.search(p.read_text(encoding="utf-8", errors="replace"))
                if m:
                    return m.group(1)
            except Exception:
                pass
    return ""


def _is_junction(p: Path) -> bool:
    try:
        return p.is_dir() and bool(p.stat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except Exception:
        return False


def _remove_tree_safely(p: Path) -> None:
    """Remove a stale core item. Junctions are unlinked (never recursed into);
    ordinary files/dirs are deleted. Backups live outside the tree in .upgrade."""
    if _is_junction(p):
        common.remove_junction(str(p))
        return
    if p.is_dir():
        shutil.rmtree(p)
    else:
        p.unlink(missing_ok=True)


def upgrade_instance(iid: str, dry_run: bool = False, jid: str | None = None) -> dict:
    """Sync ComfyUI core files from the base clone source into one instance.

    Only core items under ComfyUI/ are touched; instance data (custom_nodes,
    models, user, input/output, workflows, yaml, .git) is preserved. Existing
    items are backed up to <instance>/.upgrade/<timestamp>/ before replacement,
    so the operation is reversible. Refuses to run while the instance is up.

    Returns a report: {id, before, after, changed:[], added:[], removed:[],
                       preserved:[], backup, dry_run}.
    """
    jid = jid or "manual"
    rec = get_instance(iid)
    if rec is None:
        raise common.SafeError(f"实例不存在：{iid}")
    if iid == "inst-default":
        raise common.SafeError("基准实例就是克隆源本身，无需升级；请升级基准目录后新建/升级其它实例")
    pid = int(rec.get("pid") or 0)
    if _pid_alive(pid):
        raise common.SafeError("实例正在运行，请先停止再升级")

    base = Path(rec["path"])
    base_root = resolve_root(base)
    src = resolve_root(_setup_path("clone_source"))
    if not src.exists():
        raise common.SafeError(f"克隆源不存在：{src}")
    if not base_root.exists():
        raise common.SafeError(f"实例目录不存在：{base_root}")
    common.check_path_safety(str(base_root))

    before = _read_core_version(base_root)
    after = _read_core_version(src)
    report = {"id": iid, "name": rec.get("name", ""), "before": before, "after": after,
              "changed": [], "added": [], "removed": [], "preserved": [],
              "backup": "", "dry_run": dry_run, "source": str(src)}

    src_items = {p.name for p in src.iterdir()}
    dst_items = {p.name for p in base_root.iterdir()}
    # Names that exist in the base but are instance data here are never touched.
    todo_add = sorted((src_items - dst_items) - UPGRADE_PRESERVE)
    todo_sync = sorted((src_items & dst_items) - UPGRADE_PRESERVE)
    report["preserved"] = sorted((src_items & dst_items) & UPGRADE_PRESERVE)

    def _same(s: Path, t: Path) -> bool:
        """True when a source file equals the instance copy (core file unchanged)."""
        try:
            if s.is_dir() or t.is_dir():
                return False
            if s.stat().st_size != t.stat().st_size:
                return False
            a = s.read_bytes()
            b = t.read_bytes()
            return a == b
        except OSError:
            return False

    stale = sorted((dst_items - src_items) - UPGRADE_PRESERVE)
    report["removed"] = list(stale)

    def _sync_item(s: Path, t: Path) -> str:
        """Copy one core item from base to instance. Returns changed/unchanged/skipped."""
        if s.is_dir():
            # Merge directory: copy files that differ, skip instance-only files.
            for root, dirs, files in os.walk(s):
                rel = Path(root).relative_to(s)
                td = t / rel
                td.mkdir(parents=True, exist_ok=True)
                for fn in files:
                    sf = Path(root) / fn
                    tf = td / fn
                    if _same(sf, tf):
                        continue
                    shutil.copy2(sf, tf)
                    report["changed"].append(str(tf.relative_to(base_root)))
            return "changed"
        if _same(s, t):
            return "unchanged"
        shutil.copy2(s, t)
        report["changed"].append(t.name)
        return "changed"

    if dry_run:
        # Cheap preview: list candidates and estimate changed core files.
        report["added"] = list(todo_add)
        for name in todo_sync:
            s, t = src / name, base_root / name
            if s.is_dir():
                cnt = 0
                for root, _, files in os.walk(s):
                    rel = Path(root).relative_to(s)
                    td = t / rel
                    for fn in files:
                        sf = Path(root) / fn
                        tf = td / fn
                        if not _same(sf, tf):
                            cnt += 1
                if cnt:
                    report["changed"].append(f"{name}/ ({cnt} files differ)")
            elif not _same(s, t):
                report["changed"].append(name)
        common.log(f"upgrade dry-run {iid}: {before}->{after} changed={len(report['changed'])}", jid)
        return report

    backup_root = base / ".upgrade"
    backup_root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = backup_root / stamp
    backup.mkdir(parents=True, exist_ok=True)

    try:
        # Backup first. Include stale items removed by the upgrade so rollback
        # can restore the full prior core state. Stamps are second-resolution;
        # a same-second collision just folds into the same backup folder.
        for name in list(dict.fromkeys(todo_add + todo_sync + stale)):
            s, t = src / name, base_root / name
            if t.exists() or _is_junction(t):
                dest = backup / name
                if t.is_dir():
                    shutil.copytree(t, dest, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
                else:
                    shutil.copy2(t, dest)
        report["backup"] = str(backup)

        for name in todo_add:
            s, t = src / name, base_root / name
            _sync_item(s, t)
            report["added"].append(name)

        for name in todo_sync:
            _sync_item(src / name, base_root / name)

        # Remove core items that no longer exist in the base (never preserve list).
        # report["removed"] is already the planned stale list from above.
        for name in stale:
            t = base_root / name
            if t.exists() or _is_junction(t):
                _remove_tree_safely(t)
    except Exception:
        # Best-effort in-place rollback from the backup for items we already touched.
        if backup.exists():
            try:
                for name in todo_add + todo_sync:
                    t = base_root / name
                    b = backup / name
                    if b.exists():
                        if t.exists() or _is_junction(t):
                            _remove_tree_safely(t)
                        if b.is_dir():
                            shutil.copytree(b, t, symlinks=True)
                        else:
                            shutil.copy2(b, t)
            except Exception:
                pass
        raise

    d = ensure_registry()
    target = _find(d["instances"], iid)
    if target is not None:
        target["upgraded_at"] = common.now_str()
        target["core_version"] = after
        save_registry(d)
    common.log(f"upgrade {iid}: {before}->{after} changed={len(report['changed'])} "
               f"added={len(report['added'])} removed={len(report['removed'])} backup={backup}", jid)
    return report


def rollback_upgrade(iid: str, backup_path: str, jid: str | None = None) -> dict:
    """Restore core items from a previous upgrade backup."""
    jid = jid or "manual"
    rec = get_instance(iid)
    if rec is None:
        raise common.SafeError(f"实例不存在：{iid}")
    pid = int(rec.get("pid") or 0)
    if _pid_alive(pid):
        raise common.SafeError("实例正在运行，请先停止再回滚")
    src = Path(backup_path)
    if not src.exists() or src.parent.name != ".upgrade":
        raise common.SafeError("备份路径无效（必须位于实例的 .upgrade 目录下）")
    base_root = resolve_root(Path(rec["path"]))
    common.check_path_safety(str(base_root))
    restored = []
    for item in src.iterdir():
        t = base_root / item.name
        if t.exists() or _is_junction(t):
            _remove_tree_safely(t)
        if item.is_dir():
            shutil.copytree(item, t, symlinks=True)
        else:
            shutil.copy2(item, t)
        restored.append(item.name)
    d = ensure_registry()
    target = _find(d["instances"], iid)
    if target is not None:
        target["upgraded_at"] = ""
        target["core_version"] = _read_core_version(base_root)
        save_registry(d)
    common.log(f"upgrade rollback {iid}: restored={restored} from {src}", jid)
    return {"restored": restored, "from": str(src)}


# --------------------------------------------------------------------------
# start / stop
# --------------------------------------------------------------------------
def parse_launch_args(value) -> list[str]:
    """Split the configured launch-args string into a safe argv list.

    Only flags/options composed of letters, digits and -_./=: are accepted;
    anything else (shell metacharacters, quotes, spaces inside a token) is
    rejected so a bad config string cannot inject extra commands.
    """
    if not value:
        return []
    parts = str(value).split()
    for p in parts:
        if not re.fullmatch(r"[-]{1,2}[\w\-./=:]+", p):
            raise common.SafeError(f"非法启动参数：{p!r}")
    return parts


def launch_args_for(rec: dict | None = None) -> list[str]:
    """Effective launch flags for an instance: global config, optional per-instance override."""
    if rec and isinstance(rec.get("launch_args"), str) and rec.get("launch_args").strip():
        return parse_launch_args(rec["launch_args"])
    return parse_launch_args(setup_config().get("launch_args", DEFAULT_LAUNCH_ARGS))


def _build_env(rec: dict) -> tuple[dict, dict]:
    ep = effective_proxy(rec)
    env = os.environ.copy()
    dl = ep["download_proxy"]
    api = ep["api_proxy"]

    # Download proxy: pip / git / HuggingFace honour both cases.
    if dl:
        env["HTTP_PROXY"] = dl
        env["HTTPS_PROXY"] = dl
        env["http_proxy"] = dl
        env["https_proxy"] = dl
    else:
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            env.pop(k, None)

    # API proxy: exposed as a dedicated var for nodes / ComfyUI API callers.
    if api:
        env["COMFY_API_PROXY"] = api
    else:
        env.pop("COMFY_API_PROXY", None)

    # Never proxy local loopback.
    no_proxy = env.get("NO_PROXY", env.get("no_proxy", ""))
    parts = [p for p in no_proxy.split(",") if p.strip()]
    for loop in ("127.0.0.1", "localhost"):
        if loop not in parts:
            parts.append(loop)
    joined = ",".join(parts)
    env["NO_PROXY"] = joined
    env["no_proxy"] = joined
    return env, ep


def start_instance(iid: str, jid: str | None = None) -> dict:
    jid = jid or "manual"
    rec = get_instance(iid)
    if rec is None:
        raise common.SafeError(f"实例不存在：{iid}")
    pid = int(rec.get("pid") or 0)
    if _pid_alive(pid):
        return {"ok": True, "already_running": True, "pid": pid, "port": rec.get("port")}

    root = Path(rec["path"])
    if not root.exists():
        raise common.SafeError(f"实例目录不存在：{root}")
    py = root / "python_embeded" / "python.exe"
    comfy_root = resolve_root(root)
    main = comfy_root / "main.py"
    if not py.exists():
        raise common.SafeError(f"找不到 python：{py}")
    if not main.exists():
        raise common.SafeError(f"找不到 main.py：{main}")
    port = int(rec.get("port") or 8188)
    if port_in_use(port):
        raise common.SafeError(f"端口 {port} 已被占用，无法启动")

    env, ep = _build_env(rec)
    extra_args = launch_args_for(rec)
    LOG_SUBDIR.mkdir(parents=True, exist_ok=True)
    lf = LOG_SUBDIR / f"{iid}.log"
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    argv = [str(py), "-s", str(main), "--port", str(port)] + extra_args
    common.log(f"start instance {iid}: {' '.join(argv)} (dl={ep['download_proxy']!r} api={ep['api_proxy']!r})", jid)
    try:
        with open(lf, "ab") as out:
            proc = subprocess.Popen(
                argv,
                cwd=str(root), env=env, stdout=out, stderr=subprocess.STDOUT,
                creationflags=flags,
            )
    except Exception as e:
        raise common.SafeError(f"启动失败：{e}")

    d = ensure_registry()
    target = _find(d["instances"], iid)
    target["pid"] = proc.pid
    target["started_at"] = common.now_str()
    save_registry(d)
    common.log(f"instance started: {iid} pid={proc.pid}", jid)
    return {"ok": True, "pid": proc.pid, "port": port, "log": str(lf)}


def stop_instance(iid: str, jid: str | None = None) -> dict:
    jid = jid or "manual"
    rec = get_instance(iid)
    if rec is None:
        raise common.SafeError(f"实例不存在：{iid}")
    pid = int(rec.get("pid") or 0)
    if not _pid_alive(pid):
        d = ensure_registry()
        target = _find(d["instances"], iid)
        target["pid"] = None
        target["started_at"] = ""
        save_registry(d)
        return {"ok": True, "already_stopped": True}

    common.log(f"stop instance {iid} pid={pid}", jid)
    # /T kills the process tree; ComfyUI may spawn helpers.
    r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, text=True, timeout=30)
    ok = r.returncode == 0 or not _pid_alive(pid)
    if ok:
        d = ensure_registry()
        target = _find(d["instances"], iid)
        target["pid"] = None
        target["started_at"] = ""
        save_registry(d)
    common.log(f"instance stop exit={r.returncode} ok={ok}: {(r.stdout or '')[-300:]}", jid)
    return {"ok": ok, "pid": pid, "detail": (r.stdout + r.stderr).strip()[-300:]}
