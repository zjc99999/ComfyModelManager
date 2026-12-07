"""Shared helpers: paths, subprocess wrappers, logging, manifests, safety guards.

Standard library only. All destructive helpers go through check_path_safety()
and require an explicit caller-side confirmation in the API layer.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = ROOT / "state"
LOG_DIR = ROOT / "logs"
JOBS_DIR = STATE_DIR / "jobs"
REPORTS_DIR = STATE_DIR / "reports"
MANIFESTS_DIR = STATE_DIR / "manifests"
MANIFEST_PATH = MANIFESTS_DIR / "manifest.json"
CONFIG_PATH = STATE_DIR / "config.json"

for _d in (STATE_DIR, LOG_DIR, JOBS_DIR, REPORTS_DIR, MANIFESTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# ComfyUI known model categories, and user-defined categories seen in the wild.
KNOWN_DIRS = [
    "checkpoints", "configs", "diffusion_models", "unet", "text_encoders",
    "clip", "loras", "vae", "controlnet", "clip_vision", "upscale_models",
    "vae_approx", "latent_upscale_models", "embeddings", "audio_encoders",
    "style_models", "hypernetworks", "model_patches", "frame_interpolation",
    "photomaker", "background_removal", "gligen", "optical_flow", "detection",
    "diffusers", "sams", "gligen", "classifiers", "datasets",
]
USER_DIRS = [
    "LLM", "audiodit", "Qwen3-TTS", "qwen-tts", "Qwen3-ASR", "IndexTTS-2",
    "vosr2", "tts", "stt", "SEEDVR2", "Apt_File", "skills", "ollama", "onnx",
]
ALL_DIRS = list(dict.fromkeys(KNOWN_DIRS + USER_DIRS))

# yaml key -> accepted folder names under a base path
YAML_MAP = {
    "checkpoints": ["checkpoints"],
    "configs": ["configs"],
    "loras": ["loras"],
    "vae": ["vae"],
    "vae_approx": ["vae_approx"],
    "controlnet": ["controlnet", "t2i_adapter"],
    "clip_vision": ["clip_vision"],
    "style_models": ["style_models"],
    "embeddings": ["embeddings"],
    "diffusers": ["diffusers"],
    "hypernetworks": ["hypernetworks"],
    "photomaker": ["photomaker"],
    "classifiers": ["classifiers"],
    "model_patches": ["model_patches"],
    "audio_encoders": ["audio_encoders"],
    "background_removal": ["background_removal"],
    "frame_interpolation": ["frame_interpolation"],
    "geometry_estimation": ["geometry_estimation"],
    "optical_flow": ["optical_flow"],
    "detection": ["detection"],
    "upscale_models": ["upscale_models"],
    "latent_upscale_models": ["latent_upscale_models"],
    "gligen": ["gligen"],
    "diffusion_models": ["diffusion_models", "unet"],
    "text_encoders": ["text_encoders", "clip"],
    "custom_nodes": ["custom_nodes"],
    "datasets": ["datasets"],
}


class SafeError(Exception):
    """Raised for a refused operation (safety or validation)."""


def now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str, job_id: str | None = None) -> None:
    line = f"[{now_str()}] {msg}\n"
    with open(LOG_DIR / "app.log", "a", encoding="utf-8") as f:
        f.write(line)
    if job_id:
        jf = JOBS_DIR / f"{job_id}.log"
        with open(jf, "a", encoding="utf-8") as f:
            f.write(line)


def load_json(path: Path, default):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def get_config() -> dict:
    return load_json(CONFIG_PATH, {})


def set_config(data: dict) -> None:
    save_json(CONFIG_PATH, data)


def load_manifest() -> dict:
    return load_json(MANIFEST_PATH, {"version": 1, "created": now_str(), "ops": [], "backups": {}})


def save_manifest(m: dict) -> None:
    save_json(MANIFEST_PATH, m)


def add_manifest_op(op: dict) -> None:
    m = load_manifest()
    m.setdefault("ops", []).append(op)
    save_manifest(m)


def is_junction(path: str | Path) -> bool:
    p = Path(path)
    try:
        return p.exists() and bool(p.stat(follow_symlinks=False).st_file_attributes & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT
    except Exception:
        return False


def read_junction_target(path: str | Path) -> str | None:
    p = Path(path)
    if not is_junction(p):
        return None
    try:
        target = os.readlink(p)
        # os.readlink on Windows junctions returns a \\?\-prefixed path
        if target.startswith("\\\\?\\"):
            target = target[4:]
        return target
    except Exception:
        return None


def norm(p: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def check_path_safety(path: str | Path, allow_roots: list[str] | None = None) -> str:
    """Validate a path is absolute, exists-or-parent-exists, and not a system/root path.
    If allow_roots is given, path must be within one of them (after normalization).
    """
    p = norm(path)
    if len(p) < 4 or p[1:3] == ":\\" and p[3:] == "\\":
        raise SafeError(f"拒绝危险路径：{path}")
    # block system roots
    low = p.lower()
    for bad in ("c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\users\\zjc_9\\appdata"):
        if low.startswith(bad):
            raise SafeError(f"拒绝系统目录：{path}")
    if allow_roots:
        if not any(p == norm(r) or p.startswith(norm(r) + os.sep) for r in allow_roots):
            raise SafeError(f"路径不在允许范围内：{path}")
    return p


def disk_info(letter: str | None = None) -> dict | None:
    ps = ("Get-CimInstance Win32_LogicalDisk | Select-Object DeviceID,VolumeName,Size,FreeSpace | ConvertTo-Json -Compress")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30)
        data = json.loads(out.stdout)
        if isinstance(data, dict):
            data = [data]
        res = []
        for d in data:
            item = {
                "device": d.get("DeviceID"),
                "label": d.get("VolumeName") or "",
                "size_gb": round((d.get("Size") or 0) / 1024**3, 1),
                "free_gb": round((d.get("FreeSpace") or 0) / 1024**3, 1),
            }
            if letter is None or (item["device"] or "").lower() == letter.lower():
                res.append(item)
        return res[0] if letter else res
    except Exception as e:
        log(f"disk_info error: {e}")
        return None


def physical_disk_type(drive_letter: str) -> str:
    letter = drive_letter.rstrip(":\\").upper()
    ps = f"""
$d = Get-Partition -DriveLetter '{letter}' -EA SilentlyContinue | Select -First 1
if ($d) {{
  $pd = Get-PhysicalDisk -EA SilentlyContinue | Where-Object {{$_.DeviceId -eq $d.DiskNumber}} | Select -First 1
  if ($pd) {{ $pd.MediaType }} else {{ 'Unknown' }}
}} else {{ 'Unknown' }}
"""
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30)
        v = out.stdout.strip()
        if "SSD" in v.upper():
            return "SSD"
        if "HDD" in v.upper():
            return "HDD"
        return v or "Unknown"
    except Exception:
        return "Unknown"


def dir_stats(path: str | Path) -> dict:
    p = Path(path)
    size = 0
    files = 0
    if not p.exists():
        return {"size_gb": 0.0, "files": 0, "exists": False}
    try:
        if p.is_file():
            return {"size_gb": round(p.stat().st_size / 1024**3, 3), "files": 1, "exists": True}
        for root, dirs, fs in os.walk(p, followlinks=False):
            dirs[:] = [d for d in dirs if not is_junction(Path(root) / d)]
            for f in fs:
                try:
                    size += (Path(root) / f).stat().st_size
                    files += 1
                except OSError:
                    pass
    except Exception as e:
        log(f"dir_stats error {p}: {e}")
    return {"size_gb": round(size / 1024**3, 3), "files": files, "exists": True}


def list_subdirs(path: str | Path) -> list[dict]:
    p = Path(path)
    out = []
    if not p.exists() or not p.is_dir():
        return out
    try:
        for child in p.iterdir():
            if not child.is_dir():
                continue
            st = dir_stats(child)
            out.append({
                "name": child.name,
                "path": str(child),
                "size_gb": st["size_gb"],
                "files": st["files"],
                "is_junction": is_junction(child),
                "target": read_junction_target(child),
            })
    except Exception as e:
        log(f"list_subdirs error {p}: {e}")
    return sorted(out, key=lambda x: -x["size_gb"])


def find_comfy_processes() -> list[dict]:
    ps = "Get-CimInstance Win32_Process -Filter \"Name='python.exe' or Name='pythonw.exe'\" | Where-Object {$_.CommandLine -match 'main\\.py' -and $_.CommandLine -notmatch 'ComfyModelManager'} | Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30)
        raw = out.stdout.strip()
        if not raw:
            return []
        data = json.loads(raw)
        return data if isinstance(data, list) else [data]
    except Exception:
        return []


def robocopy(src: str, dst: str, move: bool, job_id: str | None = None,
             extra: list[str] | None = None, on_file=None) -> tuple[int, str]:
    """Run robocopy, streaming output line by line.

    on_file(path, size_str) is called for every copied/moved file so callers can
    report fine-grained progress. Never follows junctions (/XJ).
    /NFL is deliberately omitted so per-file lines are produced.
    """
    src, dst = str(src), str(dst)
    cmd = ["robocopy", src, dst, "/E", "/COPY:DAT", "/DCOPY:DAT", "/XJ",
           "/MT:16", "/R:1", "/W:1", "/NDL", "/NP"]
    if move:
        cmd.append("/MOVE")
    if extra:
        cmd.extend(extra)
    log(f"robocopy: {' '.join(cmd)}", job_id)
    if on_file is None:
        try:
            p = subprocess.run(cmd, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=24 * 3600)
            tail = (p.stdout or "")[-4000:]
            log(f"robocopy exit={p.returncode}", job_id)
            return p.returncode, tail
        except Exception as e:
            log(f"robocopy exception: {e}", job_id)
            return 999, str(e)

    import re
    lines: list[str] = []
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", bufsize=1)
        for line in p.stdout:
            lines.append(line)
            m = re.match(r"^\s*(New File|Moved|Copied|Updated|Same)\s+.*$", line)
            if m:
                parts = [x.strip() for x in line.split("\t") if x.strip()]
                path = parts[-1] if parts else ""
                size = ""
                if len(parts) >= 2:
                    size = parts[-2]
                if re.search(r"[A-Za-z]:\\", path):
                    if m.group(1) in ("New File", "Moved", "Copied", "Updated"):
                        on_file(path, size)
        rc = p.wait()
        tail = "".join(lines)[-4000:]
        log(f"robocopy exit={rc}", job_id)
        return rc, tail
    except Exception as e:
        log(f"robocopy exception: {e}", job_id)
        return 999, str(e)


def mkjunction(link: str, target: str, job_id: str | None = None) -> tuple[bool, str]:
    link, target = str(link), str(target)
    if Path(link).exists() or is_junction(link):
        return False, f"链接已存在：{link}"
    Path(link).parent.mkdir(parents=True, exist_ok=True)
    cmd = ["cmd", "/c", "mklink", "/J", link, target]
    log(f"mklink: {' '.join(cmd)}", job_id)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        ok = p.returncode == 0
        msg = (p.stdout + p.stderr).strip()
        log(f"mklink exit={p.returncode} {msg}", job_id)
        return ok, msg
    except Exception as e:
        log(f"mklink exception: {e}", job_id)
        return False, str(e)


def remove_junction(link: str, job_id: str | None = None) -> tuple[bool, str]:
    p = Path(link)
    if not is_junction(p):
        return False, f"不是联接，拒绝删除：{link}"
    try:
        import subprocess as sp
        r = sp.run(["cmd", "/c", "rmdir", str(p)], capture_output=True, text=True, timeout=30)
        ok = r.returncode == 0
        log(f"rmdir junction exit={r.returncode} {link}", job_id)
        return ok, (r.stdout + r.stderr).strip()
    except Exception as e:
        return False, str(e)


def new_job(kind: str) -> str:
    jid = f"{kind}-{int(time.time())}-{uuid.uuid4().hex[:6]}"
    (JOBS_DIR / f"{jid}.log").write_text("", encoding="utf-8")
    return jid


def write_job_status(jid: str, status: str, extra: dict | None = None) -> None:
    d = {"id": jid, "status": status, "updated": now_str()}
    if extra:
        d.update(extra)
    save_json(JOBS_DIR / f"{jid}.json", d)


def read_job_status(jid: str) -> dict | None:
    return load_json(JOBS_DIR / f"{jid}.json", None)


def job_log(jid: str) -> str:
    p = JOBS_DIR / f"{jid}.log"
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def list_jobs() -> list[dict]:
    """List every job we have a status file for, newest first.

    Used by the log viewer so the user can pick a specific task. Reads only
    the small *.json status files, never the (potentially large) log bodies.
    """
    import re
    out = []
    for p in JOBS_DIR.glob("*.json"):
        jid = p.stem
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", jid):
            continue
        d = load_json(p, {})
        if not isinstance(d, dict):
            continue
        lp = JOBS_DIR / f"{jid}.log"
        # Jobs created by jobs.start() carry kind in id prefix "<kind>-<ts>-<uuid>";
        # finish() overwrites the status json with the result dict and drops kind,
        # so fall back to the id prefix for a readable label in the log viewer.
        kind = d.get("kind", "") or jid.rsplit("-", 2)[0]
        out.append({
            "id": jid,
            "kind": kind,
            "status": d.get("status", ""),
            "updated": d.get("updated", ""),
            "error": d.get("error", ""),
            "has_log": lp.exists(),
            "log_size": lp.stat().st_size if lp.exists() else 0,
        })
    out.sort(key=lambda x: (x.get("updated") or "", x.get("id") or ""), reverse=True)
    return out
