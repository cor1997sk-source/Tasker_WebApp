#!/usr/bin/env python3
"""Simple task progress tracker.

Standard library only - runs on Windows and Linux with Python 3.8+.

Usage:
    python server.py               # http://127.0.0.1:8000
    python server.py --port 9000
    python server.py --host 0.0.0.0  # allow access from other machines
"""

import argparse
import csv
import hmac
import io
import json
import os
import re
import threading
import uuid
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

CSV_FIELDS = ["id", "name", "priority", "total", "done", "days", "created"]
PRIORITIES = ["highest", "high", "medium", "low", "lowest"]
DEFAULT_PRIORITY = "medium"


def clean_priority(value):
    value = str(value or "").strip().lower()
    return value if value in PRIORITIES else DEFAULT_PRIORITY

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
CONFIG_FILE = Path(os.environ.get("TRACKER_CONFIG", BASE_DIR / "config.json"))
DATA_FILE = Path(os.environ.get("TASKS_FILE", BASE_DIR / "tasks.json"))

DEFAULT_CONFIG = {
    "app_name": "Tracker",
    "version": "1.0.0",
    "passcode": "2010",
    "host": "127.0.0.1",
    "port": 8000,
    "increment_step": 1,
    "page_size": 25,
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    cfg["passcode"] = str(cfg["passcode"])
    cfg["increment_step"] = max(1, int(cfg["increment_step"]))
    cfg["page_size"] = max(1, int(cfg["page_size"]))
    return cfg


CONFIG = load_config()

_lock = threading.Lock()


def passcode_ok(value):
    return hmac.compare_digest(str(value or "").encode(), CONFIG["passcode"].encode())


# ---------------------------------------------------------------- storage ---
def load_tasks():
    if not DATA_FILE.exists():
        return []
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            tasks = json.load(f)
    except (json.JSONDecodeError, OSError):
        return []
    for t in tasks:  # tasks saved before priorities existed
        t["priority"] = clean_priority(t.get("priority"))
    return tasks


def save_tasks(tasks):
    tmp = DATA_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(tasks, f, indent=2)
    os.replace(tmp, DATA_FILE)  # atomic on both Windows and POSIX


def find(tasks, task_id):
    return next((t for t in tasks if t["id"] == task_id), None)


# ---------------------------------------------------------- import/export ---
def tasks_to_csv(tasks):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_FIELDS, extrasaction="ignore", lineterminator="\r\n")
    writer.writeheader()
    for t in tasks:
        writer.writerow(t)
    return buf.getvalue()


def parse_import(fmt, content):
    """Return a list of raw task dicts from JSON or CSV text."""
    content = content.lstrip("﻿")  # Excel adds a BOM to CSV files
    if fmt == "json":
        data = json.loads(content)
        if isinstance(data, dict):
            data = data.get("tasks", [])
        if not isinstance(data, list):
            raise ValueError("JSON must be a list of tasks")
        return [d for d in data if isinstance(d, dict)]
    if fmt == "csv":
        reader = csv.DictReader(io.StringIO(content))
        if not reader.fieldnames or "name" not in [f.strip().lower() for f in reader.fieldnames]:
            raise ValueError("CSV needs a header row with at least: name, total, days")
        return [{(k or "").strip().lower(): (v or "").strip() for k, v in row.items()} for row in reader]
    raise ValueError("Format must be json or csv")


def normalize_task(raw):
    """Validate one imported task. Returns a clean dict or None if it's unusable."""
    name = str(raw.get("name") or "").strip()[:200]
    try:
        total = int(float(raw.get("total")))
        days = int(float(raw.get("days")))
        done = int(float(raw.get("done") or 0))
    except (TypeError, ValueError):
        return None
    if not name or total <= 0 or days <= 0:
        return None
    try:
        created = date.fromisoformat(str(raw.get("created") or "")[:10]).isoformat()
    except ValueError:
        created = date.today().isoformat()
    task_id = str(raw.get("id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", task_id):
        task_id = uuid.uuid4().hex[:12]
    return {"id": task_id, "name": name, "priority": clean_priority(raw.get("priority")),
            "total": total, "done": max(0, min(total, done)), "days": days, "created": created}


def import_tasks(raw_items):
    """Merge into existing tasks: matching id -> update, otherwise add."""
    added = updated = skipped = 0
    with _lock:
        tasks = load_tasks()
        by_id = {t["id"]: t for t in tasks}
        for raw in raw_items:
            task = normalize_task(raw)
            if task is None:
                skipped += 1
            elif task["id"] in by_id:
                by_id[task["id"]].update(task)
                updated += 1
            else:
                tasks.append(task)
                by_id[task["id"]] = task
                added += 1
        save_tasks(tasks)
    return {"added": added, "updated": updated, "skipped": skipped}


# ---------------------------------------------------------------- handler ---
class Handler(BaseHTTPRequestHandler):
    server_version = "TaskTracker/1.0"

    # -- helpers --
    def _send_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, msg, status=HTTPStatus.BAD_REQUEST):
        self._send_json({"error": msg}, status)

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 10_000_000:
            raise ValueError("Request too large")
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def _send_file(self, path, ctype):
        try:
            data = path.read_bytes()
        except OSError:
            return self._error("Not found", HTTPStatus.NOT_FOUND)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        print("[%s] %s" % (self.log_date_time_string(), fmt % args))

    # -- routes --
    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path
        if path == "/api/export":
            fmt = (parse_qs(url.query).get("format") or ["json"])[0].lower()
            with _lock:
                tasks = load_tasks()
            stamp = date.today().isoformat()
            if fmt == "csv":
                data = tasks_to_csv(tasks).encode("utf-8-sig")  # BOM so Excel reads UTF-8
                ctype = "text/csv; charset=utf-8"
            elif fmt == "json":
                data = json.dumps(tasks, indent=2).encode("utf-8")
                ctype = "application/json; charset=utf-8"
            else:
                return self._error("Format must be json or csv")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Disposition",
                             'attachment; filename="tracker-tasks-%s.%s"' % (stamp, fmt))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        if path in ("/", "/index.html"):
            return self._send_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
        if path == "/api/tasks":
            with _lock:
                return self._send_json(load_tasks())
        if path == "/api/config":
            # Public settings only - never send the passcode to the browser.
            return self._send_json({
                "app_name": CONFIG["app_name"],
                "version": CONFIG["version"],
                "increment_step": CONFIG["increment_step"],
                "page_size": CONFIG["page_size"],
                "priorities": PRIORITIES,
            })
        self._error("Not found", HTTPStatus.NOT_FOUND)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        try:
            body = self._read_json()
        except (ValueError, json.JSONDecodeError) as e:
            return self._error("Invalid JSON: %s" % e)

        # Check the delete passcode
        if path == "/api/unlock":
            if passcode_ok(body.get("passcode")):
                return self._send_json({"ok": True})
            return self._error("Wrong passcode", HTTPStatus.FORBIDDEN)

        # Import tasks: {"format": "json"|"csv", "content": "<file text>"}
        if path == "/api/import":
            try:
                raw = parse_import(str(body.get("format", "")).lower(), str(body.get("content", "")))
            except (ValueError, json.JSONDecodeError, csv.Error) as e:
                return self._error("Could not read file: %s" % e)
            return self._send_json(import_tasks(raw))

        # Create task
        if path == "/api/tasks":
            name = str(body.get("name", "")).strip()
            try:
                total = int(body.get("total"))
                days = int(body.get("days"))
            except (TypeError, ValueError):
                return self._error("Total and estimated days must be whole numbers")
            if not name:
                return self._error("Task name is required")
            if total <= 0 or days <= 0:
                return self._error("Total and estimated days must be greater than 0")
            task = {
                "id": uuid.uuid4().hex[:12],
                "name": name[:200],
                "priority": clean_priority(body.get("priority")),
                "total": total,
                "done": 0,
                "days": days,
                "created": date.today().isoformat(),
            }
            with _lock:
                tasks = load_tasks()
                tasks.append(task)
                save_tasks(tasks)
            return self._send_json(task, HTTPStatus.CREATED)

        parts = path.strip("/").split("/")

        # Change priority: /api/tasks/<id>/priority  {"priority": "high"}
        if len(parts) == 4 and parts[:2] == ["api", "tasks"] and parts[3] == "priority":
            value = str(body.get("priority", "")).lower()
            if value not in PRIORITIES:
                return self._error("Priority must be one of: %s" % ", ".join(PRIORITIES))
            with _lock:
                tasks = load_tasks()
                task = find(tasks, parts[2])
                if not task:
                    return self._error("Task not found", HTTPStatus.NOT_FOUND)
                task["priority"] = value
                save_tasks(tasks)
            return self._send_json(task)

        # Increment / decrement: /api/tasks/<id>/increment
        if len(parts) == 4 and parts[:2] == ["api", "tasks"] and parts[3] in ("increment", "decrement"):
            try:
                step = int(body.get("step", CONFIG["increment_step"]))
            except (TypeError, ValueError):
                return self._error("Step must be a whole number")
            if parts[3] == "decrement":
                step = -step
            with _lock:
                tasks = load_tasks()
                task = find(tasks, parts[2])
                if not task:
                    return self._error("Task not found", HTTPStatus.NOT_FOUND)
                task["done"] = max(0, min(task["total"], task["done"] + step))
                save_tasks(tasks)
            return self._send_json(task)

        self._error("Not found", HTTPStatus.NOT_FOUND)

    def do_DELETE(self):
        parts = self.path.split("?", 1)[0].strip("/").split("/")
        if len(parts) == 3 and parts[:2] == ["api", "tasks"]:
            if not passcode_ok(self.headers.get("X-Passcode")):
                return self._error("Wrong passcode", HTTPStatus.FORBIDDEN)
            with _lock:
                tasks = load_tasks()
                remaining = [t for t in tasks if t["id"] != parts[2]]
                if len(remaining) == len(tasks):
                    return self._error("Task not found", HTTPStatus.NOT_FOUND)
                save_tasks(remaining)
            return self._send_json({"ok": True})
        self._error("Not found", HTTPStatus.NOT_FOUND)


# ------------------------------------------------------------------- main ---
def main():
    parser = argparse.ArgumentParser(description="%s v%s" % (CONFIG["app_name"], CONFIG["version"]))
    parser.add_argument("--host", default=os.environ.get("HOST", CONFIG["host"]))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", CONFIG["port"])))
    args = parser.parse_args()

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    shown = "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    print("%s v%s running at http://%s:%d  (Ctrl+C to stop)"
          % (CONFIG["app_name"], CONFIG["version"], shown, args.port))
    print("Config file: %s" % CONFIG_FILE)
    print("Data file: %s" % DATA_FILE)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
