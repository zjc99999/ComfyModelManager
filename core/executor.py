"""Migration executor, config generator, rollback, hot/cold tuning."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import common, jobs, planner

SAFE_ROOTS_CACHE: dict[str, list[str]] = {}


def _reg_safe_roots(src_models: str, repo: str) -> None:
    SAFE_ROOTS_CACHE["models"] = [common.norm(src_models), common.norm(repo)]


def migrate(src_models: str, repo: str, dirs: list[str], merge_existing: bool = False,
            e_old_models: str | None = None, jid: str | None = None) -> dict:
    """Move selected dirs from src_models into repo, then create junctions at src.
    merge_existing: copy E-install's own models into repo first (no /MOVE).
    """
    jid = jid or "manual"
    _reg_safe_roots(src_models, repo)
    src, dst = Path(src_models), Path(repo)
    common.check_path_safety(src, [common.norm(src)])
    common.check_path_safety(dst, [common.norm(dst)])
    dst.mkdir(parents=True, exist_ok=True)
    manifest = common.load_manifest()
    ops = []

    # 0. merge existing E-install models (copy, keep originals)
    # Skip when e_old points at the same directory as src: the move step below
    # handles those files, and merging first would create Same-skip residue.
    same_source = bool(e_old_models) and common.norm(e_old_models) == common.norm(src)
    if same_source:
        jobs.event(jid, "progress", {"stage": "skipmerge", "reason": "same-source"})
    if merge_existing and e_old_models and not same_source:
        eo = Path(e_old_models)
        for d in ("checkpoints", "audio_encoders", "diffusion_models", "vae_approx",
                  "latent_upscale_models", "upscale_models", "loras", "vae",
                  "text_encoders", "clip", "controlnet"):
            s = eo / d
            if s.exists() and not common.is_junction(s):
                jobs.event(jid, "progress", {"stage": "merge", "dir": d})
                rc, _ = common.robocopy(str(s), str(dst / d), False, jid)
                if rc >= 8:
                    raise common.SafeError(f"并入已有模型失败：{d} (rc={rc})")
                ops.append({"action": "merge_copy", "src": str(s), "dst": str(dst / d)})

    # 1. break qwen-tts junction if present (link only), remembering its target
    q = src / "qwen-tts"
    qwen_original_target = None
    if common.is_junction(q):
        qwen_original_target = common.read_junction_target(str(q))
        ok, msg = common.remove_junction(str(q), jid)
        jobs.event(jid, "progress", {"stage": "unlink", "dir": "qwen-tts", "ok": ok, "msg": msg})
        if not ok:
            raise common.SafeError(f"无法移除 qwen-tts 联接：{msg}")
        ops.append({"action": "unlink", "path": str(q), "target": qwen_original_target})

    # 2. move each selected real directory
    done = []
    for i, name in enumerate(dirs):
        if name not in common.ALL_DIRS and not planner.re_safe(name):
            raise common.SafeError(f"非法目录名：{name}")
        s = src / name
        t = dst / name
        if not s.exists() or common.is_junction(s):
            jobs.event(jid, "progress", {"stage": "skip", "dir": name, "reason": "not-real-dir"})
            continue
        total_files = sum(1 for _ in s.rglob("*") if _.is_file()) if s.exists() else 0
        jobs.event(jid, "progress", {"stage": "move", "dir": name, "index": i + 1,
                                     "total": len(dirs), "total_files": total_files})
        counter = {"n": 0}

        def on_file(path, size, _d=name):
            counter["n"] += 1
            jobs.event(jid, "progress", {"stage": "file", "dir": _d,
                                         "file": Path(path).name, "size": size,
                                         "index": counter["n"], "total_files": total_files})

        rc, _ = common.robocopy(str(s), str(t), True, jid, on_file=on_file)
        if rc >= 8:
            raise common.SafeError(f"迁移失败：{name} (rc={rc})")
        if s.exists():
            # robocopy skips files whose copy already exists at target with
            # identical size/time (Same). Those are safe to remove from source.
            # Require BOTH size and mtime to match (tolerate 2s granularity).
            for f in s.iterdir():
                if f.is_file():
                    counterpart = t / f.name
                    if counterpart.exists():
                        fs, cs = f.stat(), counterpart.stat()
                        if fs.st_size == cs.st_size and abs(fs.st_mtime - cs.st_mtime) < 2:
                            f.unlink()
            remaining = list(s.iterdir())
            if remaining:
                raise common.SafeError(f"{s} 仍有 {len(remaining)} 个未迁移项（目标无对应副本），需人工检查")
            try:
                s.rmdir()
            except OSError:
                pass
        ops.append({"action": "move", "src": str(s), "dst": str(t)})
        done.append(name)
        jobs.event(jid, "progress", {"stage": "moved", "dir": name, "done": len(done), "total": len(dirs)})

    # 3. recreate junctions at original paths
    for name in done:
        link = src / name
        target = dst / name
        if not link.exists():
            ok, msg = common.mkjunction(str(link), str(target), jid)
            if not ok:
                raise common.SafeError(f"建立联接失败：{link} - {msg}")
            ops.append({"action": "junction", "link": str(link), "target": str(target)})
    # Restore qwen-tts so the alias never disappears:
    #  - if Qwen3-TTS was migrated, point at the repo copy
    #  - else point back to its original local target (Qwen3-TTS still on src)
    if not (src / "qwen-tts").exists():
        if (dst / "Qwen3-TTS").exists():
            qwen_target = str(dst / "Qwen3-TTS")
        elif qwen_original_target and Path(qwen_original_target).exists():
            qwen_target = qwen_original_target
        else:
            qwen_target = None
        if qwen_target:
            ok, _ = common.mkjunction(str(src / "qwen-tts"), qwen_target, jid)
            if ok:
                ops.append({"action": "junction", "link": str(src / "qwen-tts"), "target": qwen_target})
            else:
                common.log(f"WARN: failed to restore qwen-tts junction -> {qwen_target}", jid)

    manifest.setdefault("ops", []).extend(ops)
    manifest.setdefault("migrations", []).append({
        "time": common.now_str(), "src": str(src), "repo": str(dst),
        "dirs": done, "merge_existing": merge_existing,
    })
    common.save_manifest(manifest)
    jobs.event(jid, "progress", {"stage": "done", "moved": done})
    return {"moved": done, "ops": len(ops)}


def configure(e_comfy_root: str, repo: str, e_models: str | None = None,
              port: int = 8189, jid: str | None = None) -> dict:
    """Write E-side extra_model_paths.yaml and junctions for custom dirs."""
    jid = jid or "manual"
    root = Path(e_comfy_root)
    models = Path(e_models) if e_models else root / "models"
    if not root.exists():
        raise common.SafeError(f"ComfyUI 目录不存在：{root}")
    if not models.exists():
        raise common.SafeError(f"models 目录不存在：{models}")
    lines = [
        "# Generated by ComfyModelManager",
        f"shared_repo:",
        f"    base_path: {repo}",
        "    is_default: true",
    ]
    for key, folders in common.YAML_MAP.items():
        if key == "custom_nodes":
            continue
        present = [f for f in folders if (Path(repo) / f).exists()]
        if not present:
            continue
        if len(present) == 1:
            lines.append(f"    {key}: {present[0]}")
        else:
            lines.append(f"    {key}: |")
            for f in present:
                lines.append(f"        {f}")
    yaml_path = root / "extra_model_paths.yaml"
    backup = None
    if yaml_path.exists():
        backup = str(yaml_path) + ".bak"
        shutil.copy2(yaml_path, backup)
    yaml_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    linked = []
    custom = ["LLM", "audiodit", "Qwen3-TTS", "Qwen3-ASR", "IndexTTS-2",
              "vosr2", "tts", "stt", "SEEDVR2", "Apt_File", "sams"]
    for d in custom:
        target = Path(repo) / d
        link = models / d
        if target.exists() and not link.exists():
            ok, _ = common.mkjunction(str(link), str(target), jid)
            if ok:
                linked.append(d)

    ops = [{"action": "configure", "yaml": str(yaml_path), "backup": backup,
            "linked": linked, "port": port}]
    m = common.load_manifest()
    m.setdefault("ops", []).extend(ops)
    m.setdefault("configs", []).append({"time": common.now_str(), "root": str(root), "yaml": str(yaml_path), "backup": backup})
    common.save_manifest(m)

    bat = root.parent / f"run-port-{port}.bat"
    if not bat.exists():
        bat.write_text(
            f"@echo off\ncd /d \"{root}\"\n.\\python_embeded\\python.exe -s main.py --port {port}\npause\n",
            encoding="utf-8",
        )
    return {"yaml": str(yaml_path), "backup": backup, "junctions": linked, "bat": str(bat)}


def verify(src_models: str, repo: str, e_models: str | None = None) -> dict:
    issues = []
    src, dst = Path(src_models), Path(repo)
    for name in common.ALL_DIRS:
        link = src / name
        target = dst / name
        if link.exists() and common.is_junction(link):
            actual = common.read_junction_target(str(link))
            if actual and common.norm(actual) != common.norm(target):
                # qwen-tts legitimately points at Qwen3-TTS
                if not (name == "qwen-tts" and common.norm(actual) == common.norm(str(dst / "Qwen3-TTS"))):
                    issues.append(f"{name} 联接目标异常：{actual}")
        elif link.exists() and not common.is_junction(link):
            st = common.dir_stats(link)
            if st["size_gb"] > 0.5:
                issues.append(f"{name} 仍是本地实体目录（{st['size_gb']} GB），未迁移")
    if e_models:
        for name in ["LLM", "audiodit", "Qwen3-TTS", "Qwen3-ASR", "IndexTTS-2"]:
            link = Path(e_models) / name
            if link.exists() and not common.is_junction(link):
                issues.append(f"E 端 {name} 未建联接")
    d = common.disk_info(src.drive)
    return {
        "ok": not issues, "issues": issues,
        "src_free_gb": d["free_gb"] if d else None,
        "repo_size_gb": common.dir_stats(dst)["size_gb"],
    }


def rollback(jid: str | None = None) -> dict:
    """Reverse all recorded move/junction/unlink ops (last migration first)."""
    jid = jid or "manual"
    m = common.load_manifest()
    mig = m.get("migrations", [])
    if not mig:
        raise common.SafeError("没有可回滚的迁移记录")
    last = mig[-1]
    src, repo = Path(last["src"]), Path(last["repo"])
    ops = [o for o in m.get("ops", [])]
    reverted = []

    # remove junctions first
    for o in reversed(ops):
        if o.get("action") == "junction":
            link = Path(o["link"])
            if common.is_junction(link):
                ok, _ = common.remove_junction(str(link), jid)
                if ok:
                    reverted.append(f"deleted junction {link.name}")
    # move dirs back
    for name in reversed(last.get("dirs", [])):
        s, t = repo / name, src / name
        if s.exists() and not t.exists():
            jobs.event(jid, "progress", {"stage": "rollback", "dir": name})
            rc, _ = common.robocopy(str(s), str(t), True, jid)
            if rc >= 8:
                raise common.SafeError(f"回滚失败：{name} (rc={rc})")
            reverted.append(f"moved back {name}")
    # restore qwen-tts junction using its recorded original target
    if not (src / "qwen-tts").exists():
        orig = next((o.get("target") for o in ops
                     if o.get("action") == "unlink" and Path(o.get("path", "")).name == "qwen-tts"), None)
        target = orig if orig and Path(orig).exists() else (
            str(src / "Qwen3-TTS") if (src / "Qwen3-TTS").exists() else None)
        if target:
            common.mkjunction(str(src / "qwen-tts"), target, jid)

    m["migrations"] = mig[:-1]
    common.save_manifest(m)
    return {"reverted": reverted, "remaining_migrations": len(m["migrations"])}


HOT_FOLDER = "_hot"          # local hot folder inside models/
HOT_SECTION = "hot_models"   # our section name inside D-side extra_model_paths.yaml


def _yaml_sections(text: str) -> list[tuple[str, list[str]]]:
    """Split a yaml file into (top-level-key, lines) sections, preserving order."""
    sections: list[tuple[str, list[str]]] = []
    name: str | None = None
    lines: list[str] = []
    for line in text.splitlines():
        stripped = line.rstrip()
        if stripped and not line.startswith((" ", "\t", "#")) and stripped.endswith(":"):
            if name is not None:
                sections.append((name, lines))
            name = stripped[:-1]
            lines = [line]
        else:
            lines.append(line)
    if name is not None:
        sections.append((name, lines))
    return sections


def _sync_hot_yaml(src_models: Path, hot_entries: list[dict]) -> str:
    """(Re)write the D-side extra_model_paths.yaml 'hot_models' section.
    Other top-level sections are preserved verbatim.
    """
    comfy_root = src_models.parent
    yaml_path = comfy_root / "extra_model_paths.yaml"
    old = yaml_path.read_text(encoding="utf-8", errors="replace") if yaml_path.exists() else ""

    by_dir: dict[str, list[str]] = {}
    for e in hot_entries:
        by_dir.setdefault(e["dir"], []).append(e["file"])

    sections = [(k, v) for k, v in _yaml_sections(old) if k != HOT_SECTION]
    if by_dir:
        section = [f"{HOT_SECTION}:"]
        section.append(f"    base_path: {src_models}")
        section.append("    is_default: false")
        for d in by_dir:
            section.append(f"    {d}: {HOT_FOLDER}/{d}")
        sections.append((HOT_SECTION, section))
    # no hot entries -> omit the section entirely (avoid a null yaml section)
    out = []
    for _, lines in sections:
        while lines and lines[-1].strip() == "":
            lines.pop()
        out.extend(lines)
        out.append("")
    yaml_path.write_text("\n".join(out), encoding="utf-8")
    return str(yaml_path)


def hot_cold(src_models: str, repo: str, name: str, file_name: str, jid: str | None = None) -> dict:
    """Bring ONE model file to the local SSD without breaking the directory junction.

    Strategy for standard categories:
      - copy only that file into <models>/_hot/<category>/
      - add a 'hot_models' entry to D-side extra_model_paths.yaml so the
        category scans both the hot folder and the (still-junction) local folder
      - all other models stay visible from the shared repo; only one file's
        worth of SSD space is consumed; fully reversible via cold().

    User-defined categories (LLM, audiodit, Qwen3-TTS, ...) are not known to
    ComfyUI's yaml mapping, so they fall back to a full-directory copy.
    """
    jid = jid or "manual"
    src, dst = Path(src_models), Path(repo)
    repo_dir = dst / name
    target_file = repo_dir / file_name
    if not target_file.exists():
        raise common.SafeError(f"仓库中不存在模型文件：{file_name}")
    if not planner.re_safe(name) or "/" in file_name or "\\" in file_name:
        raise common.SafeError("目录名或文件名不合法")

    m = common.load_manifest()
    entries = m.setdefault("hot_cold", [])

    # already hot?
    if any(e.get("dir") == name and e.get("file") == file_name for e in entries):
        raise common.SafeError(f"该模型已回热：{name}\\{file_name}")

    if name in common.YAML_MAP and name != "custom_nodes":
        # --- standard category: single-file hot folder ---
        local_dir = src / HOT_FOLDER / name
        local_dir.mkdir(parents=True, exist_ok=True)
        local_file = local_dir / file_name
        jobs.event(jid, "progress", {"stage": "hotcopy", "dir": name, "file": file_name, "mode": "single"})
        shutil.copy2(target_file, local_file)
        entries.append({
            "time": common.now_str(), "dir": name, "file": file_name,
            "local": str(local_file), "repo": str(target_file), "mode": "single",
        })
        yaml_path = _sync_hot_yaml(src, entries)
        common.save_manifest(m)
        return {
            "dir": name, "file": file_name, "local_path": str(local_file),
            "mode": "single", "yaml": yaml_path,
            "note": "只回热了这一个文件（占用约 %.1f GB）；其余模型仍通过原联接从 E 盘可见。"
                    % (target_file.stat().st_size / 1024**3),
        }

    # --- user-defined category: full-directory copy (yaml can't help here) ---
    link = src / name
    if common.is_junction(link):
        actual = common.read_junction_target(str(link))
        if not actual or common.norm(actual) != common.norm(repo_dir):
            raise common.SafeError(f"联接目标不是共享仓库：{actual}")
        ok, msg = common.remove_junction(str(link), jid)
        if not ok:
            raise common.SafeError(f"移除联接失败：{msg}")
        link.mkdir(parents=True, exist_ok=True)
    jobs.event(jid, "progress", {"stage": "hotcopy", "dir": name, "mode": "full"})
    rc, _ = common.robocopy(str(repo_dir), str(link), False, jid)
    if rc >= 8:
        raise common.SafeError(f"整目录回热失败：{name} (rc={rc})")
    entries.append({
        "time": common.now_str(), "dir": name, "file": file_name,
        "local": str(link / file_name), "repo": str(target_file), "mode": "full",
    })
    common.save_manifest(m)
    return {
        "dir": name, "file": file_name, "local_path": str(link / file_name),
        "mode": "full",
        "note": "⚠ 自定义目录无法用 yaml 映射，已把整个目录复制到本地（占用约 %.1f GB）。"
                % (common.dir_stats(link)["size_gb"]),
    }


KEEP_SECTION = "workflow_keep"
KEEP_ROOT = "_workflow_keep"   # top-level folder on SSD, OUTSIDE any junction


def _sync_keep_yaml(src_models: Path, keep_entries: list[dict]) -> str | None:
    """(Re)write the D-side yaml 'workflow_keep' section for files kept on SSD.

    Kept files live at <models>/_workflow_keep/<dir>/ so they physically stay on
    the source (SSD) drive, never through a dir junction onto the HDD repo.
    """
    comfy_root = src_models.parent
    yaml_path = comfy_root / "extra_model_paths.yaml"
    old = yaml_path.read_text(encoding="utf-8", errors="replace") if yaml_path.exists() else ""
    by_dir: dict[str, bool] = {}
    for e in keep_entries:
        by_dir[e["dir"]] = True
    sections = [(k, v) for k, v in _yaml_sections(old) if k != KEEP_SECTION]
    if by_dir:
        section = [f"{KEEP_SECTION}:"]
        section.append(f"    base_path: {src_models}")
        section.append("    is_default: false")
        for d in by_dir:
            section.append(f"    {d}: {KEEP_ROOT}/{d}")
        sections.append((KEEP_SECTION, section))
    out = []
    for _, lines in sections:
        while lines and lines[-1].strip() == "":
            lines.pop()
        out.extend(lines)
        out.append("")
    yaml_path.write_text("\n".join(out), encoding="utf-8")
    return str(yaml_path)


def migrate_keep(src_models: str, repo: str, keep_files: list[dict], keep_dirs: list[str],
                 jid: str | None = None) -> dict:
    """Workflow-keep migration.

    For each affected dir:
      - whole-keep dirs: leave untouched (stay local on SSD)
      - partial dirs: copy kept files into <models>/_workflow_keep/<dir>/ (on
        SSD, outside the junction), move the dir to repo, junction the original
        path, then write yaml so the category sees both locations.
      - other dirs: normal move + junction.
    """
    jid = jid or "manual"
    src, dst = Path(src_models), Path(repo)
    common.check_path_safety(src, [common.norm(src)])
    common.check_path_safety(dst, [common.norm(dst)])
    dst.mkdir(parents=True, exist_ok=True)
    keep_set = {d for d in keep_dirs}
    kept_by_dir: dict[str, list[str]] = {}
    for f in keep_files:
        kept_by_dir.setdefault(f["dir"], []).append(f["name"])

    m = common.load_manifest()
    ops = []
    migrated = []
    # dirs to process = every dir that has kept files, plus all other real dirs
    all_dirs = set(kept_by_dir) | keep_set
    all_dirs |= {p.name for p in src.iterdir() if p.is_dir() and not common.is_junction(p) and
                 any(p.iterdir())}
    total = len(all_dirs)
    idx = 0
    for name in sorted(all_dirs):
        s = src / name
        t = dst / name
        if not s.exists() and not (src / KEEP_ROOT / name).exists():
            continue
        if name in keep_set:
            jobs.event(jid, "progress", {"stage": "skipkeep", "dir": name, "reason": "whole-dir"})
            continue
        if common.is_junction(s):
            continue
        if not s.exists():
            continue
        idx += 1
        keep_names = kept_by_dir.get(name, [])
        jobs.event(jid, "progress", {"stage": "keep", "dir": name, "index": idx,
                                     "total": total, "kept": len(keep_names)})

        # 1. copy kept files into top-level <models>/_workflow_keep/<dir>/ on SSD
        if keep_names:
            dest_keep = src / KEEP_ROOT / name
            dest_keep.mkdir(parents=True, exist_ok=True)
            for kn in keep_names:
                kf = s / kn
                if kf.exists() and kf.is_file():
                    import shutil as _sh
                    _sh.copy2(kf, dest_keep / kn)
            jobs.event(jid, "progress", {"stage": "file", "dir": name,
                                         "file": f"(保留 {len(keep_names)} 个到 SSD)",
                                         "index": idx, "total_files": total})

        # 2. move the whole dir to repo (kept files also get a copy in repo, fine)
        def on_file(path, size, _d=name):
            jobs.event(jid, "progress", {"stage": "file", "dir": _d,
                                         "file": Path(path).name, "size": size,
                                         "index": idx, "total_files": total})

        rc, _ = common.robocopy(str(s), str(t), True, jid, on_file=on_file)
        if rc >= 8:
            raise common.SafeError(f"迁移失败：{name} (rc={rc})")
        if s.exists():
            for f in list(s.iterdir()):
                if f.is_file():
                    c = t / f.name
                    if c.exists():
                        fs, cs = f.stat(), c.stat()
                        if fs.st_size == cs.st_size and abs(fs.st_mtime - cs.st_mtime) < 2:
                            f.unlink()
            leftovers = list(s.iterdir())
            if leftovers:
                raise common.SafeError(f"{s} 仍有 {len(leftovers)} 个未迁移项，需人工检查")
            try:
                s.rmdir()
            except OSError:
                pass
        # 3. recreate junction at original path -> repo
        ok, msg = common.mkjunction(str(s), str(t), jid)
        if not ok:
            raise common.SafeError(f"建立联接失败：{s} - {msg}")
        ops.append({"action": "move", "src": str(s), "dst": str(t), "mode": "keep"})
        migrated.append(name)
        jobs.event(jid, "progress", {"stage": "moved", "dir": name, "done": idx, "total": total})

    # write yaml 'workflow_keep' section for kept files
    keep_entries = []
    for d, names in kept_by_dir.items():
        for n in names:
            keep_entries.append({"dir": d, "file": n})
    yaml_path = _sync_keep_yaml(src, keep_entries)

    m.setdefault("ops", []).extend(ops)
    m.setdefault("migrations", []).append({
        "time": common.now_str(), "src": str(src), "repo": str(dst),
        "dirs": migrated, "mode": "keep", "keep_dirs": keep_dirs,
    })
    m.setdefault("keep_state", []).append({"time": common.now_str(), "keep_entries": keep_entries})
    common.save_manifest(m)
    jobs.event(jid, "progress", {"stage": "done", "moved": migrated})
    return {"moved": migrated, "kept_files": len(keep_entries), "yaml": yaml_path}


def cold(src_models: str, name: str, file_name: str, jid: str | None = None) -> dict:
    """Undo a hot-cold operation: delete the local hot file and refresh yaml."""
    jid = jid or "manual"
    m = common.load_manifest()
    entries = m.get("hot_cold", [])
    hit = next((e for e in entries if e.get("dir") == name and e.get("file") == file_name), None)
    if not hit:
        raise common.SafeError(f"没有找到回热记录：{name}\\{file_name}")
    local = Path(hit["local"])
    yaml_path = None

    if hit.get("mode") == "single":
        if local.exists() and local.is_file():
            local.unlink()
            jobs.event(jid, "progress", {"stage": "cold", "file": file_name})
        try:
            if local.parent.exists() and not any(local.parent.iterdir()):
                local.parent.rmdir()
        except OSError:
            pass
        yaml_path = _sync_hot_yaml(Path(src_models), [e for e in entries if e is not hit])
    else:
        # full mode: local dir is a pure copy of the repo; delete it and restore junction
        local_dir = local.parent
        repo_dir = Path(hit["repo"]).parent
        if local_dir.exists() and not common.is_junction(local_dir):
            shutil.rmtree(local_dir)
            jobs.event(jid, "progress", {"stage": "cold", "dir": name, "mode": "full"})
        if repo_dir.exists() and not local_dir.exists():
            ok, msg = common.mkjunction(str(local_dir), str(repo_dir), jid)
            if not ok:
                raise common.SafeError(f"恢复联接失败：{msg}")

    m["hot_cold"] = [e for e in entries if e is not hit]
    common.save_manifest(m)
    return {"dir": name, "file": file_name, "yaml": yaml_path, "note": "已撤销回热，本地副本已删除，联接/配置已还原。"}


def hot_list() -> list[dict]:
    return common.load_manifest().get("hot_cold", [])

