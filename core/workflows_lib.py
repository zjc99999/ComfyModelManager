"""Phase 3 workflow library: catalogue, scene tagging, dependency extraction,
snapshots/rollback and per-scene bundle export/import.

Read-only with respect to ComfyUI installations except for two explicit user
actions: restore_snapshot() writes a workflow JSON back to its source path, and
import_bundle() writes workflow JSONs into a target instance. Nothing here
touches models, nodes or the E/D stores.

Standard library only. The catalogue lives in state/workflows_lib.json;
snapshot copies live under state/workflow_snapshots/<id>/<timestamp>.json.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path

from . import common, workflow as wfmod, instances

LIB_PATH = common.STATE_DIR / "workflows_lib.json"
SNAP_DIR = common.STATE_DIR / "workflow_snapshots"
EXPORT_DIR = common.STATE_DIR / "workflow_exports"
ASSET_SOURCE = "asset-old"

# Scene guesses from workflow names / folder names. First match wins.
SCENE_RULES: list[tuple[str, tuple[str, ...]]] = [
    # More specific / function-based scenes first, so "Qwen3-TTS" → TTS语音
    # rather than being swallowed by the generic "qwen" image rule.
    ("TTS语音", ("tts", "voice", "speech", "indextts", "cosyvoice", "语音", "配音", "音色")),
    ("H3视频", ("h3", "minimax", "vace", "wan", "video", "视频", "图生视频")),
    ("音乐", ("yue", "music", "suno", "音乐", "歌曲", "伴奏")),
    ("Qwen图像", ("qwen", "image", "flux", "sd", "图像", "绘图", "写真")),
]
DEFAULT_SCENE = "杂项"


def _blank_lib() -> dict:
    return {"version": 1, "created": common.now_str(), "workflows": [], "last_scan": {}}


def load_lib() -> dict:
    d = common.load_json(LIB_PATH, None)
    if not isinstance(d, dict):
        d = _blank_lib()
    d.setdefault("version", 1)
    d.setdefault("workflows", [])
    d.setdefault("last_scan", {})
    return d


def save_lib(d: dict) -> None:
    common.save_json(LIB_PATH, d)


def _wf_id(source: str, rel: str) -> str:
    raw = f"{source}|{rel}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


def _guess_scene(name: str, group: str) -> str:
    text = f"{name} {group}".lower()
    for scene, keys in SCENE_RULES:
        if any(k in text for k in keys):
            return scene
    return DEFAULT_SCENE


def _node_deps(path: Path) -> dict:
    """Extract node types + non-core node IDs from a workflow JSON."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
    except Exception:
        return {"types": [], "custom": []}
    types: set[str] = set()
    custom: set[str] = set()
    nodes = data.get("nodes") if isinstance(data, dict) else None
    if isinstance(nodes, list):
        for n in nodes:
            if not isinstance(n, dict):
                continue
            t = n.get("type")
            if isinstance(t, str) and t:
                types.add(t)
            props = n.get("properties") if isinstance(n.get("properties"), dict) else {}
            for key in ("cnr_id", "aux_id"):
                v = props.get(key)
                if isinstance(v, str) and v and v != "comfy-core":
                    custom.add(v)
    return {"types": sorted(types), "custom": sorted(custom)}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def scan_source(comfy_root: str, source: str, label: str, jid: str | None = None) -> dict:
    """Scan workflows of one source; replace that source's records in the catalogue."""
    scan = wfmod.scan_workflows(comfy_root)
    records = []
    for w in scan["workflows"]:
        p = Path(w["path"])
        deps = wfmod.parse_deps(str(p))
        nd = _node_deps(p)
        wid = _wf_id(source, w["rel"])
        records.append({
            "id": wid,
            "source": source,
            "source_label": label,
            "name": w["name"],
            "rel": w["rel"],
            "group": w["group"],
            "path": w["path"],
            "size_kb": w["size_kb"],
            "scene": _guess_scene(w["name"], w["group"]),
            "scene_override": False,
            "models": deps["files"],
            "model_dirs": deps["dirs"],
            "node_types": nd["types"],
            "node_packages": nd["custom"],
            "sha256": _sha256(p),
            "snapshots": [],
        })
    lib = load_lib()
    lib["workflows"] = [x for x in lib.get("workflows", []) if x.get("source") != source] + records
    lib.setdefault("last_scan", {})[source] = {
        "time": common.now_str(), "root": scan["base"],
        "label": label, "count": len(records),
    }
    save_lib(lib)
    if jid:
        from . import jobs
        jobs.event(jid, "info", {"message": f"已登记 {len(records)} 个工作流（来源 {label}）"})
    return {"source": source, "count": len(records), "scenes": summary()["scenes"]}


def summary() -> dict:
    lib = load_lib()
    recs = lib.get("workflows", [])
    scenes: dict[str, int] = {}
    sources: dict[str, int] = {}
    for w in recs:
        scenes[w.get("scene", DEFAULT_SCENE)] = scenes.get(w.get("scene", DEFAULT_SCENE), 0) + 1
        sources[w.get("source", "")] = sources.get(w.get("source", ""), 0) + 1
    return {
        "total": len(recs), "scenes": scenes, "sources": sources,
        "workflows": sorted(recs, key=lambda x: (x.get("scene", ""), x.get("name", ""))),
        "last_scan": lib.get("last_scan", {}),
    }


def get_workflow(wid: str) -> dict | None:
    return next((w for w in load_lib().get("workflows", []) if w.get("id") == wid), None)


def set_scene(wid: str, scene: str) -> dict:
    lib = load_lib()
    for w in lib.get("workflows", []):
        if w.get("id") == wid:
            w["scene"] = scene
            w["scene_override"] = True
            save_lib(lib)
            return w
    raise common.SafeError(f"工作流不存在：{wid}")


def resolve_models(wid: str, models_path: str) -> dict:
    """Resolve a workflow's referenced model filenames against a models dir."""
    w = get_workflow(wid)
    if w is None:
        raise common.SafeError(f"工作流不存在：{wid}")
    idx = wfmod.build_index(models_path)
    found, missing = [], []
    for m in w.get("models", []):
        rels = idx["files"].get(m.lower(), [])
        if rels:
            found.append({"file": m, "rels": rels})
        else:
            missing.append(m)
    return {"id": wid, "models_path": models_path, "found": found, "missing": missing}


# --------------------------------------------------------------------------
# snapshots / rollback
# --------------------------------------------------------------------------
def snapshot_workflow(wid: str) -> dict:
    w = get_workflow(wid)
    if w is None:
        raise common.SafeError(f"工作流不存在：{wid}")
    p = Path(w["path"])
    if not p.exists():
        raise common.SafeError(f"工作流文件已不存在：{p}")
    ts = common.now_str().replace(":", "").replace(" ", "_")
    d = SNAP_DIR / wid
    d.mkdir(parents=True, exist_ok=True)
    dst = d / f"{ts}.json"
    shutil.copy2(p, dst)
    lib = load_lib()
    snaps = []
    for x in lib.get("workflows", []):
        if x.get("id") == wid:
            snaps = x.get("snapshots")
            if not isinstance(snaps, list):
                snaps = []
            snaps.append({"time": common.now_str(), "file": str(dst),
                          "sha256": w.get("sha256", "")})
            x["snapshots"] = snaps
    save_lib(lib)
    return {"id": wid, "file": str(dst), "count": len(snaps)}


def list_snapshots(wid: str) -> list[dict]:
    w = get_workflow(wid)
    return (w or {}).get("snapshots", [])


def restore_snapshot(wid: str, index: int) -> dict:
    w = get_workflow(wid)
    if w is None:
        raise common.SafeError(f"工作流不存在：{wid}")
    snaps = w.get("snapshots", [])
    if index < 0 or index >= len(snaps):
        raise common.SafeError(f"快照序号越界：{index}")
    src = Path(snaps[index]["file"])
    if not src.exists():
        raise common.SafeError(f"快照文件不存在：{src}")
    dst = Path(w["path"])
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    lib = load_lib()
    for x in lib.get("workflows", []):
        if x.get("id") == wid:
            x["sha256"] = _sha256(dst)
    save_lib(lib)
    return {"id": wid, "restored": str(dst), "from": str(src)}


# --------------------------------------------------------------------------
# per-scene bundle export / import
# --------------------------------------------------------------------------
def export_scene(scene: str) -> dict:
    recs = [w for w in load_lib().get("workflows", []) if w.get("scene") == scene]
    if not recs:
        raise common.SafeError(f"场景下没有工作流：{scene}")
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    ts = common.now_str().replace(":", "").replace(" ", "_")
    safe = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", scene) or "scene"
    dst = EXPORT_DIR / f"{safe}_{ts}.zip"
    manifest = {"scene": scene, "exported": common.now_str(), "workflows": []}
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for w in recs:
            p = Path(w["path"])
            if not p.exists():
                continue
            arc = f"{safe}/{w['rel']}"
            z.write(p, arc)
            manifest["workflows"].append({
                "name": w["name"], "rel": w["rel"], "scene": w["scene"],
                "sha256": w.get("sha256", ""),
            })
        z.writestr(f"{safe}/manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return {"file": str(dst), "scene": scene, "count": len(manifest["workflows"])}


def import_bundle(zip_path: str, instance_id: str) -> dict:
    zp = Path(zip_path)
    if not zp.exists() or zp.suffix.lower() != ".zip":
        raise common.SafeError(f"不是有效的 zip：{zip_path}")
    inst = instances.get_instance(instance_id)
    if inst is None:
        raise common.SafeError(f"实例不存在：{instance_id}")
    root = Path(inst["path"])
    base = root / "user" / "default" / "workflows"
    if not (root / "custom_nodes").exists() and (root / "ComfyUI" / "custom_nodes").exists():
        base = root / "ComfyUI" / "user" / "default" / "workflows"
    added, skipped = [], []
    with zipfile.ZipFile(zp) as z:
        for name in z.namelist():
            if name.endswith(".json") and name != "manifest.json" and "/manifest.json" not in name:
                rel = Path(name)
                # strip the leading scene directory; preserve remaining folders
                target = base.joinpath(*rel.parts[1:]) if len(rel.parts) > 1 else base / rel.name
                target.parent.mkdir(parents=True, exist_ok=True)
                z.extract(name, EXPORT_DIR / "_unpack" / instance_id)
                extracted = EXPORT_DIR / "_unpack" / instance_id / name
                shutil.copy2(extracted, target)
                added.append(str(target))
    shutil.rmtree(EXPORT_DIR / "_unpack" / instance_id, ignore_errors=True)
    # refresh this instance's catalogue entry
    scan = wfmod.scan_workflows(str(root))
    return {"instance": instance_id, "base": str(base), "added": added, "skipped": skipped,
            "instance_workflow_count": scan["count"]}
