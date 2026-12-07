#!/usr/bin/env python3
"""ComfyModelManager - ComfyUI model migration manager.

Local Web tool, standard library only. Run: python server.py
Then open http://127.0.0.1:8770
"""
from __future__ import annotations

import json
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from core import common, scanner, planner, executor, jobs, snapshot, workflow, instances, nodes, workflows_lib, ssd_pool  # noqa: E402

HOST = "127.0.0.1"
PORT = 8770
WEB = ROOT / "web"


def json_bytes(data) -> bytes:
    return json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        common.log("HTTP " + (fmt % args))

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code: int = 200):
        self._send(code, json_bytes(data))

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length", 0))
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        q = parse_qs(u.query)
        try:
            if path == "/" or path == "/index.html":
                return self._serve_file(WEB / "index.html", "text/html; charset=utf-8")
            if path == "/app.js":
                return self._serve_file(WEB / "app.js", "application/javascript; charset=utf-8")
            if path == "/style.css":
                return self._serve_file(WEB / "style.css", "text/css; charset=utf-8")
            if path == "/api/ping":
                return self._json({"ok": True, "time": common.now_str()})
            if path == "/api/disks":
                disks = common.disk_info()
                for d in disks or []:
                    d["type"] = common.physical_disk_type(d["device"])
                return self._json({"disks": disks, "processes": common.find_comfy_processes()})
            if path == "/api/config":
                return self._json({"config": common.get_config()})
            if path == "/api/manifest":
                return self._json({"manifest": common.load_manifest()})
            if path == "/api/job/status":
                jid = q.get("id", [""])[0]
                return self._json({"job": jobs.status(jid)})
            if path == "/api/job/events":
                jid = q.get("id", [""])[0]
                j = jobs.get(jid)
                if j is None:
                    return self._json({"error": "unknown job", "events": []}, 404)
                return self._json({"id": jid, "done": j["done"], "events": j["events"]})
            if path == "/api/jobs":
                return self._json({"jobs": common.list_jobs()})
            if path == "/api/logs":
                source_kind = q.get("source", [""])[0].strip()
                if source_kind == "instance":
                    iid = q.get("id", [""])[0].strip()
                    if not all(c.isalnum() or c in "._-" for c in iid):
                        return self._json({"error": "非法实例 ID"}, 400)
                    p = instances.LOG_SUBDIR / f"{iid}.log"
                    text = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
                    tail = int(q.get("tail", ["3000"])[0] or 3000)
                    tail = max(50, min(tail, 50000))
                    needle = q.get("q", [""])[0]
                    lines = text.splitlines()
                    total = len(lines)
                    if needle:
                        lines = [ln for ln in lines if needle.lower() in ln.lower()]
                    matched = len(lines)
                    if tail and len(lines) > tail:
                        lines = lines[-tail:]
                    return self._json({"source": f"instance:{iid}", "lines": lines,
                                       "total": total, "matched": matched,
                                       "truncated": matched > len(lines),
                                       "path": str(p), "exists": p.exists()})
                jid = q.get("job", [""])[0].strip()
                tail = int(q.get("tail", ["5000"])[0] or 5000)
                tail = max(50, min(tail, 50000))
                needle = q.get("q", [""])[0]
                if jid:
                    if not all(c.isalnum() or c in "._-" for c in jid):
                        return self._json({"error": "非法任务 ID"}, 400)
                    text = common.job_log(jid)
                    source = jid
                else:
                    p = common.LOG_DIR / "app.log"
                    text = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
                    source = "app.log"
                lines = text.splitlines()
                total = len(lines)
                if needle:
                    lines = [ln for ln in lines if needle.lower() in ln.lower()]
                matched = len(lines)
                if tail and len(lines) > tail:
                    lines = lines[-tail:]
                return self._json({"source": source, "lines": lines,
                                   "total": total, "matched": matched,
                                   "truncated": matched > len(lines)})
            if path == "/api/instances":
                return self._json({"instances": instances.list_instances(),
                                   "defaults": instances.ensure_registry()["defaults"]})
            if path == "/api/setup":
                return self._json({"setup": instances.setup_config()})
            if path == "/api/instance/status":
                iid = q.get("id", [""])[0]
                return self._json({"status": instances.instance_status(iid)})
            if path == "/api/snapshots":
                return self._json({"snapshots": snapshot.list_snapshots()})
            if path == "/api/nodes":
                return self._json({"result": nodes.summary()})
            if path == "/api/workflow-lib":
                return self._json({"result": workflows_lib.summary()})
            if path == "/api/workflow-lib/snapshots":
                wid = q.get("id", [""])[0]
                return self._json({"snapshots": workflows_lib.list_snapshots(wid)})
            if path == "/api/ssd-pool":
                return self._json({"result": ssd_pool.status()})
            if path == "/api/ssd-pool/candidates":
                cat = q.get("category", [""])[0]
                return self._json({"result": ssd_pool.list_candidates(cat)})
            if path == "/api/hot/list":
                return self._json({"entries": executor.hot_list()})
            if path == "/api/workflows":
                root = q.get("root", [""])[0]
                if not root:
                    return self._json({"error": "缺少 root"}, 400)
                return self._json({"result": workflow.scan_workflows(root)})
            return self._json({"error": "not found"}, 404)
        except Exception as e:
            common.log(f"GET {path} error: {e}")
            return self._json({"error": str(e)}, 500)

    def do_POST(self):
        u = urlparse(self.path)
        path = u.path
        b = self._body()
        try:
            if path == "/api/config":
                common.set_config(b)
                return self._json({"ok": True})
            if path == "/api/setup":
                try:
                    cfg = instances.save_setup(b)
                except common.SafeError as e:
                    return self._json({"error": str(e)}, 400)
                return self._json({"ok": True, "setup": cfg})
            if path == "/api/scan":
                root = b.get("root", "").strip()
                if not root:
                    return self._json({"error": "缺少 root"}, 400)
                common.check_path_safety(root)
                return self._json({"install": scanner.scan_install(root)})
            if path == "/api/scan-path":
                p = b.get("path", "").strip()
                if not p:
                    return self._json({"error": "缺少 path"}, 400)
                return self._json({"scan": scanner.scan_path(p)})
            if path == "/api/list-files":
                p = b.get("path", "").strip()
                if not p:
                    return self._json({"error": "缺少 path"}, 400)
                common.check_path_safety(p)
                folder = Path(p)
                files = []
                if folder.exists() and folder.is_dir():
                    for f in folder.iterdir():
                        if f.is_file():
                            files.append({"name": f.name, "size_gb": round(f.stat().st_size / 1024**3, 3)})
                    files.sort(key=lambda x: -x["size_gb"])
                return self._json({"files": files})
            if path == "/api/plan":
                plan = planner.build_plan(b["src"], b["repo"], b["dirs"], b.get("strategy", "all"))
                return self._json({"plan": plan})
            if path == "/api/workflow/keep":
                keep = workflow.make_keep_plan(b["root"], b["src"], b.get("workflows", []))
                plan = planner.build_keep_plan(b["src"], b["repo"], keep, b.get("dirs", []))
                return self._json({"keep": keep, "plan": plan})
            if path == "/api/migrate-keep":
                def run(jid):
                    try:
                        r = executor.migrate_keep(b["src"], b["repo"], b["keep_files"],
                                                  b.get("keep_dirs", []), jid)
                        jobs.finish(jid, r)
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("migrate-keep", run)
                return self._json({"job": jid})
            if path == "/api/migrate":
                def run(jid):
                    try:
                        r = executor.migrate(b["src"], b["repo"], b["dirs"],
                                             b.get("merge", False), b.get("e_old"), jid)
                        jobs.finish(jid, r)
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("migrate", run)
                return self._json({"job": jid})
            if path == "/api/configure":
                def run(jid):
                    try:
                        r = executor.configure(b["root"], b["repo"], b.get("e_models"), int(b.get("port", 8189)), jid)
                        jobs.finish(jid, r)
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("configure", run)
                return self._json({"job": jid})
            if path == "/api/verify":
                r = executor.verify(b["src"], b["repo"], b.get("e_models"))
                return self._json({"result": r})
            if path == "/api/migration-status":
                r = executor.migration_status(b["src"], b["repo"], b.get("dir"))
                return self._json({"result": r})
            if path == "/api/rollback":
                def run(jid):
                    try:
                        r = executor.rollback(jid)
                        jobs.finish(jid, r)
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("rollback", run)
                return self._json({"job": jid})
            if path == "/api/hotcold":
                def run(jid):
                    try:
                        r = executor.hot_cold(b["src"], b["repo"], b["dir"], b["file"], jid)
                        jobs.finish(jid, r)
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("hotcold", run)
                return self._json({"job": jid})
            if path == "/api/cold":
                def run(jid):
                    try:
                        r = executor.cold(b["src"], b["dir"], b["file"], jid)
                        jobs.finish(jid, r)
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("cold", run)
                return self._json({"job": jid})
            if path == "/api/nodes/scan":
                def run(jid):
                    try:
                        r = nodes.scan_install(b["root"], b["source"], b.get("label", b["source"]), jid)
                        jobs.finish(jid, r)
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("node-scan", run)
                return self._json({"job": jid})
            if path == "/api/nodes/verify":
                r = nodes.set_verified(b["name"], bool(b.get("verified")), b.get("note", ""))
                return self._json({"result": r})
            if path == "/api/nodes/remove":
                r = nodes.remove_node(b["name"], b.get("source"))
                return self._json({"result": r})
            if path == "/api/nodes/check":
                r = nodes.check_requirements(b.get("requirements", ""), bool(b.get("include_asset", False)))
                return self._json({"result": r})
            if path == "/api/workflow-lib/scan":
                def run(jid):
                    try:
                        r = workflows_lib.scan_source(b["root"], b["source"], b.get("label", b["source"]), jid)
                        jobs.finish(jid, r)
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("wf-scan", run)
                return self._json({"job": jid})
            if path == "/api/workflow-lib/scene":
                r = workflows_lib.set_scene(b["id"], b["scene"])
                return self._json({"result": r})
            if path == "/api/workflow-lib/resolve-models":
                r = workflows_lib.resolve_models(b["id"], b["models_path"])
                return self._json({"result": r})
            if path == "/api/workflow-lib/snapshot":
                r = workflows_lib.snapshot_workflow(b["id"])
                return self._json({"result": r})
            if path == "/api/workflow-lib/restore":
                r = workflows_lib.restore_snapshot(b["id"], int(b.get("index", -1)))
                return self._json({"result": r})
            if path == "/api/workflow-lib/export":
                r = workflows_lib.export_scene(b["scene"])
                return self._json({"result": r})
            if path == "/api/workflow-lib/import":
                r = workflows_lib.import_bundle(b["zip_path"], b["instance_id"])
                return self._json({"result": r})
            if path == "/api/snapshot/export":
                r = snapshot.export(b["root"])
                return self._json({"snapshot": r})
            if path == "/api/snapshot/restore":
                r = snapshot.restore(int(b.get("index", -1)))
                return self._json({"result": r})
            if path == "/api/proxy/defaults":
                r = instances.set_proxy_defaults(b.get("download_proxy", ""), b.get("api_proxy", ""))
                return self._json({"defaults": r})
            if path == "/api/instances/create":
                def run(jid):
                    try:
                        r = instances.create_instance(b["scene"], b.get("port"), b.get("repo"), jid)
                        jobs.finish(jid, r)
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("create-instance", run)
                return self._json({"job": jid})
            if path == "/api/instances/start":
                def run(jid):
                    try:
                        r = instances.start_instance(b["id"], jid)
                        jobs.finish(jid, r)
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("start-instance", run)
                return self._json({"job": jid})
            if path == "/api/instances/stop":
                def run(jid):
                    try:
                        r = instances.stop_instance(b["id"], jid)
                        jobs.finish(jid, r)
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("stop-instance", run)
                return self._json({"job": jid})
            if path == "/api/instances/update":
                r = instances.update_instance(b["id"], b.get("patch", {}))
                return self._json({"instance": r})
            if path == "/api/instances/remove":
                r = instances.remove_instance(b["id"])
                return self._json({"result": r})
            if path == "/api/instances/mount-repo":
                def run(jid):
                    try:
                        r = instances.mount_repo(b["id"], b.get("repo"), jid)
                        jobs.finish(jid, r)
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("mount-repo", run)
                return self._json({"job": jid})
            if path == "/api/instances/upgrade/preview":
                r = instances.upgrade_instance(b["id"], dry_run=True)
                return self._json({"preview": r})
            if path == "/api/instances/upgrade":
                def run(jid):
                    try:
                        jobs.finish(jid, instances.upgrade_instance(b["id"], jid=jid))
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("upgrade-instance", run)
                return self._json({"job": jid})
            if path == "/api/instances/upgrade/rollback":
                def run(jid):
                    try:
                        jobs.finish(jid, instances.rollback_upgrade(b["id"], b["backup"], jid))
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("rollback-upgrade", run)
                return self._json({"job": jid})
            if path == "/api/ssd-pool/promote":
                def run(jid):
                    try:
                        jobs.finish(jid, ssd_pool.promote(b["rel"], jid))
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("ssd-promote", run)
                return self._json({"job": jid})
            if path == "/api/ssd-pool/demote":
                def run(jid):
                    try:
                        jobs.finish(jid, ssd_pool.demote(b["rel"], jid))
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("ssd-demote", run)
                return self._json({"job": jid})
            if path == "/api/ssd-pool/mount":
                def run(jid):
                    try:
                        jobs.finish(jid, ssd_pool.mount(b["id"], jid))
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("ssd-mount", run)
                return self._json({"job": jid})
            if path == "/api/ssd-pool/unmount":
                def run(jid):
                    try:
                        jobs.finish(jid, ssd_pool.unmount(b["id"], jid))
                    except Exception as e:
                        jobs.event(jid, "error", {"message": str(e)})
                        jobs.finish(jid, {"error": str(e)})
                jid = jobs.start("ssd-unmount", run)
                return self._json({"job": jid})
            if path == "/api/confirm":
                # purely client-side confirmation gate acknowledgment
                return self._json({"ok": True})
            return self._json({"error": "not found"}, 404)
        except common.SafeError as e:
            return self._json({"error": str(e)}, 400)
        except Exception as e:
            common.log(f"POST {path} error: {e}")
            return self._json({"error": str(e)}, 500)

    def _serve_file(self, path: Path, ctype: str):
        if not path.exists():
            return self._json({"error": f"missing {path.name}"}, 404)
        self._send(200, path.read_bytes(), ctype)


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # Ignore benign aborted connections (browser refresh / health checks).
        import sys
        et = sys.exc_info()[0]
        if et is not None and issubclass(et, (ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def main():
    common.log(f"ComfyModelManager starting on {HOST}:{PORT}")
    srv = QuietServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}"
    common.log(f"Open {url}")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"ComfyModelManager running at {url}\nPress Ctrl+C to stop.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
