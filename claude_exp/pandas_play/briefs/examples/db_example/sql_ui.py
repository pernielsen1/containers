#!/usr/bin/env python3
"""
sql_ui.py [--port 8765] [--scripts-dir PATH] [--timeout 600]
          [--conn NAME] [--connections PATH] [--config-dir DIR]

Local web client for run_sql.py (spec: briefs/sql_ui.md). Serves sql_ui.html
on 127.0.0.1 only; scripts are real *.sql files in --scripts-dir (default
the sql/ subdirectory next to this file). Run saves the script, then runs
run_sql.py on it as a subprocess and returns its combined output. Run & table does the
same on a hidden temp copy of the script with a PRAGMA export to a temp csv appended, and
returns that csv as a table (first MAX_ROWS rows).
Every run goes through a named connection from connections.json (any driver;
the sqlite env/db now live there as sqlite_prod, sqlite_test, ...) -- --conn
only preselects one in the page. User id and
password for a driver that needs them are asked once in the page, kept in
this process's memory only, and passed to run_sql.py through environment
variables (never the command line). A failed connect forgets them.
"""
import argparse
import csv
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from connections import connections_path, resolve_config_dir
from credentials import Credentials, env_var_names
from db_drivers import get_driver
from db_drivers.base import EXIT_CONNECT_FAILED, EXIT_ROWS_FOUND

HERE = Path(__file__).resolve().parent
SEG_RE = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*$")   # one path segment, no leading dot
NAME_RE = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*\.sql$")
MAX_BODY = 1024 * 1024
MAX_ROWS = 1000
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
NUMBER_RE = re.compile(r"^-?(0|[1-9][0-9]*)(,[0-9]+)?$")   # run_sql.py csv: decimal comma, no leading zeros


class BadRequest(Exception):
    def __init__(self, message, status=400, extra=None):
        super().__init__(message)
        self.status = status
        self.extra = extra or {}


def read_connections(server):
    return json.loads(Path(server.connections).read_text(encoding="utf-8"))


def conn_needs_credentials(server, conn):
    """Validate conn against connections.json; True if its driver needs a user id/password."""
    connections = read_connections(server)
    if not isinstance(conn, str) or conn not in connections:
        raise BadRequest(f"unknown connection: {conn!r}")
    try:
        return get_driver(connections[conn].get("driver")).needs_credentials
    except ValueError as e:
        raise BadRequest(str(e))


def script_path(scripts_dir, name):
    """name is a '/'-separated path relative to scripts_dir, e.g. 'more/x.sql'."""
    bad = BadRequest(f"bad script name: {name!r}")
    if not isinstance(name, str):
        raise bad
    parts = name.split("/")
    if not all(SEG_RE.match(p) and p not in (".", "..") for p in parts) or not NAME_RE.match(parts[-1]):
        raise bad
    root = scripts_dir.resolve()
    path = (root / name).resolve()
    if root not in path.parents:
        raise bad
    return path


def dir_path(scripts_dir, name):
    """A folder inside scripts_dir ('/'-separated, same segment rules as scripts)."""
    bad = BadRequest(f"bad folder name: {name!r}")
    if not isinstance(name, str):
        raise bad
    parts = name.split("/")
    if not all(SEG_RE.match(p) and p not in (".", "..") for p in parts):
        raise bad
    root = scripts_dir.resolve()
    path = (root / name).resolve()
    if root not in path.parents:
        raise bad
    return path


def file_command(scripts_dir, op, body):
    """copy / rename (scripts, or folders with dir=true) and delete (a script,
    or an EMPTY folder). Never overwrites: an existing target is a 409."""
    is_dir = body.get("dir") is True
    resolve = dir_path if is_dir else script_path
    src = resolve(scripts_dir, body.get("name"))
    if not src.exists() or src.is_dir() != is_dir:
        raise BadRequest(f"{body.get('name')} not found", 404)
    if op == "delete":
        if is_dir:
            if any(src.iterdir()):
                raise BadRequest(f"folder not empty: {body.get('name')}")
            src.rmdir()
        else:
            src.unlink()
        return
    if op == "copy" and is_dir:
        raise BadRequest("copy works on scripts, not folders")
    dst = resolve(scripts_dir, body.get("to"))
    if not dst.parent.is_dir():
        raise BadRequest(f"folder does not exist: {body.get('to')!r}")
    if dst.exists():
        raise BadRequest(f"{body.get('to')} already exists", 409)
    if is_dir and src in dst.parents:
        raise BadRequest("cannot move a folder into itself")
    if op == "copy":
        shutil.copyfile(src, dst)
    else:
        src.rename(dst)


def list_scripts(scripts_dir):
    """(files, dirs): '/'-separated relative paths, sorted; dotted/odd names skipped."""
    root = scripts_dir.resolve()
    files, dirs = [], []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if not all(SEG_RE.match(part) for part in rel.parts):
            continue
        if p.is_dir() and not p.is_symlink():
            dirs.append(rel.as_posix())
        elif p.is_file() and NAME_RE.match(p.name):
            files.append(rel.as_posix())
    return files, dirs


def require_conn(server, body):
    """The connection a run asked for; 400 if missing/unknown, 401 if its driver
    needs a user id / password the server doesn't have yet."""
    conn = body.get("conn")
    if not conn:
        raise BadRequest("pick a connection")
    if conn_needs_credentials(server, conn) and conn not in server.credentials:
        raise BadRequest(f"user id and password needed for {conn}", 401,
                         {"needs_credentials": True, "conn": conn})
    return conn


def run_script(server, path, conn, extra_env=None):
    cmd = [sys.executable, str(HERE / "run_sql.py"), str(path), "--conn", conn,
           "--connections", str(server.connections)]
    if server.config_dir:
        cmd += ["--config-dir", str(server.config_dir)]
    child_env = dict(os.environ)
    child_env.update(extra_env or {})
    cred = server.credentials.get(conn)
    if cred:
        user_var, password_var = env_var_names(conn)
        child_env[user_var], child_env[password_var] = cred.user, cred.password
    start = time.time()
    proc = subprocess.Popen(cmd, cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", env=child_env)
    try:
        output, _ = proc.communicate(timeout=server.run_timeout)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        proc.kill()
        output, _ = proc.communicate()
        output = (output or "") + "\nTIMEOUT"
        code = -1
    result = {"exit": code, "output": output, "seconds": round(time.time() - start, 1)}
    if code == EXIT_CONNECT_FAILED:
        server.credentials.pop(conn, None)       # wrong password / server down: ask again
        result["needs_credentials"] = True
        result["conn"] = conn
    return result


def read_table(csv_path):
    """The exported csv (run_sql.py format: ';' separated, utf-8-sig) as
    {columns, rows, total, truncated}, rows capped at MAX_ROWS."""
    rows, total = [], 0
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f, delimiter=";")
        columns = next(reader, [])
        for row in reader:
            total += 1
            if total <= MAX_ROWS:
                rows.append(row)
    return {"columns": columns, "rows": rows, "total": total, "truncated": total > MAX_ROWS}


def xlsx_value(v):
    """(value, is_text) for one csv string. Plain numbers (csv notation, at most
    15 digits -- Excel's precision) become numbers, everything else is text."""
    if NUMBER_RE.match(v) and len(v.replace("-", "").replace(",", "")) <= 15:
        return (float(v.replace(",", ".")) if "," in v else int(v)), False
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    return ILLEGAL_CHARACTERS_RE.sub("", v), True


def build_xlsx(columns, rows):
    """xlsx bytes for a table of strings (as returned by read_table). Text is always
    stored as text: openpyxl would otherwise turn a string starting with '=' into a
    formula, and an invalid one makes Excel demand a repair."""
    from openpyxl import Workbook
    ok = (isinstance(columns, list) and isinstance(rows, list)
          and all(isinstance(c, str) for c in columns)
          and all(isinstance(r, list) and all(isinstance(v, str) for v in r) for r in rows))
    if not ok:
        raise BadRequest("columns and rows must be lists of strings")
    wb = Workbook()
    ws = wb.active
    for r, row in enumerate([columns] + rows, start=1):
        for c, raw in enumerate(row, start=1):
            value, is_text = (raw, True) if r == 1 else xlsx_value(raw)
            cell = ws.cell(row=r, column=c, value=value)
            if is_text:
                cell.data_type = "s"
    buf = io.BytesIO()
    wb.save(buf)
    return fix_core_dates(buf.getvalue())


def fix_core_dates(xlsx):
    """openpyxl 3.1.2 on Python 3.12 stamps docProps/core.xml with '...+00:00Z' (offset AND
    Z). That is not a valid date: Excel says the file needs repair. Rewrite as '...Z'."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(xlsx)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "docProps/core.xml":
                data = data.replace(b"+00:00Z", b"Z")
            dst.writestr(item, data)
    return out.getvalue()


def run_script_table(server, target, text, conn):
    """Run text (the script as shown) plus a trailing PRAGMA export to a temp
    csv. The temp script sits next to the real one -- hidden by its leading
    dot, so it isn't listed -- so relative includes resolve as for Run."""
    tmp_dir = Path(tempfile.mkdtemp(prefix="sql_ui_"))
    tmp_script = target.parent / f".sql_ui_{uuid.uuid4().hex}.sql"
    out_csv = tmp_dir / "result.csv"
    try:
        body = text.rstrip()
        if not body.endswith(";"):
            body += "\n;"
        tmp_script.write_text(f"{body}\nPRAGMA export = '{out_csv.as_posix()}';\n",
                              encoding="utf-8", newline="")
        eject_csv = tmp_dir / "eject.csv"       # PRAGMA fail_if_rows writes the offending rows here
        result = run_script(server, tmp_script, conn, {"RUN_SQL_EJECT_CSV": str(eject_csv)})
        if result["exit"] == 0 and out_csv.exists():
            result["table"] = read_table(out_csv)
        elif result["exit"] == EXIT_ROWS_FOUND and eject_csv.exists():
            result["table"] = read_table(eject_csv)
            result["warning"] = "PRAGMA fail_if_rows: script stopped, rows found (rolled back)"
        return result
    finally:
        tmp_script.unlink(missing_ok=True)
        shutil.rmtree(tmp_dir, ignore_errors=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_json(self, status, payload):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            # drain (bounded) so the client gets the 413 instead of a broken pipe
            remaining = min(length, 16 * MAX_BODY)
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
            self.close_connection = True
            raise BadRequest("request body too large", 413)
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            raise BadRequest("invalid JSON")

    def dispatch(self, fn):
        try:
            fn()
        except BadRequest as e:
            self.send_json(e.status, {"error": str(e), **e.extra})
        except Exception as e:  # keep the server alive, tell the client
            self.send_json(500, {"error": f"{type(e).__name__}: {e}"})

    def do_GET(self):
        self.dispatch(self.get)

    def do_POST(self):
        self.dispatch(self.post)

    def get(self):
        url = urlparse(self.path)
        srv = self.server
        if url.path == "/":
            data = (HERE / "sql_ui.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif url.path == "/api/scripts":
            files, dirs = list_scripts(srv.scripts_dir)
            connections = [{"name": n, "driver": c.get("driver"),
                            "needs_credentials": conn_needs_credentials(srv, n)}
                           for n, c in sorted(read_connections(srv).items())]
            self.send_json(200, {"scripts": files, "dirs": dirs, "conn": srv.default_conn,
                                 "connections": connections})
        elif url.path == "/api/credentials":
            # who is signed in per connection -- never the password
            self.send_json(200, {"connections": {n: c.user for n, c in srv.credentials.items()}})
        elif url.path == "/api/script":
            name = parse_qs(url.query).get("name", [""])[0]
            path = script_path(srv.scripts_dir, name)
            if not path.is_file():
                raise BadRequest(f"{name} not found", 404)
            self.send_json(200, {"name": name, "text": path.read_text(encoding="utf-8")})
        else:
            raise BadRequest("not found", 404)

    def post(self):
        srv = self.server
        path = urlparse(self.path).path
        if path == "/api/script":
            body = self.read_body()
            target = script_path(srv.scripts_dir, body.get("name"))
            if not target.parent.is_dir():
                raise BadRequest(f"folder does not exist: {body.get('name')!r}")
            target.write_text(str(body.get("text", "")), encoding="utf-8", newline="")
            self.send_json(200, {"ok": True})
        elif path == "/api/credentials":
            body = self.read_body()
            conn, user, password = body.get("conn"), body.get("user"), body.get("password")
            if not conn_needs_credentials(srv, conn):
                raise BadRequest(f"connection {conn!r} needs no user id/password")
            if not (isinstance(user, str) and user and isinstance(password, str)):
                raise BadRequest("user and password must be strings, user not empty")
            srv.credentials[conn] = Credentials(user, password)
            self.send_json(200, {"ok": True})
        elif path in ("/api/copy", "/api/rename", "/api/delete"):
            body = self.read_body()
            if not srv.run_lock.acquire(blocking=False):     # a running script may include any file
                raise BadRequest("a run is in progress", 409)
            try:
                file_command(srv.scripts_dir, path.rsplit("/", 1)[1], body)
            finally:
                srv.run_lock.release()
            self.send_json(200, {"ok": True})
        elif path == "/api/export_xlsx":
            body = self.read_body()
            data = build_xlsx(body.get("columns"), body.get("rows"))
            self.send_response(200)
            self.send_header("Content-Type", XLSX_TYPE)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif path == "/api/run_selection_table":
            # the selected text of a script, run as a hidden temporary script (see
            # run_script_table) -- the real script is NEVER written, saved or not,
            # and name need not exist (an untitled tab sends none).
            body = self.read_body()
            text = body.get("text")
            if not isinstance(text, str) or not text.strip():
                raise BadRequest("nothing selected")
            name = body.get("name")
            target = script_path(srv.scripts_dir, name) if name else srv.scripts_dir.resolve() / "scratch.sql"
            if not target.parent.is_dir():
                raise BadRequest(f"folder does not exist: {name!r}")
            conn = require_conn(srv, body)
            if not srv.run_lock.acquire(blocking=False):
                raise BadRequest("a run is already in progress", 409)
            try:
                self.send_json(200, run_script_table(srv, target, text, conn))
            finally:
                srv.run_lock.release()
        elif path in ("/api/run", "/api/run_table"):
            body = self.read_body()
            target = script_path(srv.scripts_dir, body.get("name"))
            if not target.parent.is_dir():
                raise BadRequest(f"folder does not exist: {body.get('name')!r}")
            conn = require_conn(srv, body)
            if not srv.run_lock.acquire(blocking=False):
                raise BadRequest("a run is already in progress", 409)
            try:
                target.write_text(str(body.get("text", "")), encoding="utf-8", newline="")
                if path == "/api/run":
                    result = run_script(srv, target, conn)
                else:
                    result = run_script_table(srv, target, str(body.get("text", "")), conn)
                self.send_json(200, result)
            finally:
                srv.run_lock.release()
        else:
            raise BadRequest("not found", 404)


def create_server(scripts_dir, port=8765, timeout=600, conn=None, connections=None, config_dir=None):
    config_files = resolve_config_dir(config_dir) if config_dir else None     # dies if anything is missing
    # absolute: run_sql.py runs with cwd=HERE, not the folder sql_ui was started in
    connections = connections_path(connections, config_files).resolve()
    if config_dir:
        config_dir = Path(config_dir).expanduser().resolve()
    scripts_dir = Path(scripts_dir)
    scripts_dir.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.scripts_dir = scripts_dir
    server.run_timeout = timeout
    server.default_conn = conn
    server.connections = connections
    server.config_dir = config_dir
    server.credentials = {}     # conn name -> Credentials, in memory only
    server.run_lock = threading.Lock()
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--scripts-dir", default=str(HERE / "sql"))
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--conn", help="connection preselected in the page")
    parser.add_argument("--connections", help="connections.json path (default: --config-dir's, "
                        "else app_config.json's, else next to this script)")
    parser.add_argument("--config-dir", help="directory with connections.json, udf_definitions.csv, "
                        "field_definitions.csv -- all required, no fallback")
    args = parser.parse_args()
    server = create_server(args.scripts_dir, args.port, args.timeout, args.conn, args.connections, args.config_dir)
    print(f"sql_ui: http://127.0.0.1:{server.server_address[1]}/  (scripts: {server.scripts_dir})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
