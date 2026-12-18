"""本机控制台。服务只绑定回环地址，仅接受本页的实验请求。"""

from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory
import threading
import time
import traceback
from urllib.parse import quote
import webbrowser

from . import config as cfg, console_workflow as flow

RUN = r"\d{8}_\d{6}_[a-f0-9]{6}"
WINDOW = r"EGWU_\d{8}_\d{4}"
LIMIT = 2 * 1024**3
META_LIMIT = 2 * 1024**2


class Busy(Exception):
    pass


def check_files(details, size):
    """浏览器只交给本机文件名和内容。绝不将外部路径用于落盘或读取。"""
    if not isinstance(details, list) or not 1 <= len(details) <= 4096:
        raise ValueError("请在文件夹中选择 1 至 4096 个 .nc 文件")
    names, files = set(), []
    for pair in details:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("文件清单不完整")
        name, length = pair
        if (not isinstance(name, str) or not re.fullmatch(r"[\w][\w .()-]{0,174}\.nc", name, re.I)
                or Path(name).is_reserved()):
            raise ValueError("小时文件名无效，请保留原始 .nc 文件名")
        if type(length) is not int or not 0 < length <= 32 * 1024**2:
            raise ValueError(f"{name} 为空或超过单文件 32 MB 限制")
        if name.casefold() in names:
            raise ValueError(f"存在同名小时文件 {name}，请选择单一数据目录")
        names.add(name.casefold())
        files.append((name[:-3]+".nc", length))
    if sum(n for _, n in files) != size or size > LIMIT:
        raise ValueError("文件大小与清单不符或超过 2 GB")
    return files


class Console(ThreadingHTTPServer):
    def __init__(self, output, port):
        self.output = output.resolve()
        self.output.mkdir(parents=True, exist_ok=True)
        self.token = secrets.token_urlsafe(28)
        self.home = flow.console_html(token=self.token).encode()
        self.lock = threading.RLock()
        self.render = threading.Lock()
        self.stopping = threading.Event()
        self.job = {"state": "idle"}
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = "http://127.0.0.1:" + str(self.server_port)

    def snapshot(self):
        with self.lock:
            return dict(self.job)

    def reserve(self, name):
        with self.lock:
            if self.job["state"] == "busy":
                raise Busy("已有实验在运行")
            self.stopping.clear()
            run_id = datetime.now().strftime("%Y%m%d_%H%M%S_") + secrets.token_hex(3)
            self.job = dict(id=run_id, source=name, state="busy", progress=0,
                            phase="接收本地文件", detail="", started=time.time())
            return run_id

    def update(self, amount, phase, detail):
        if self.stopping.is_set():
            raise flow.Cancelled()
        with self.lock:
            self.job.update(progress=amount, phase=phase, detail=detail)

    def finish(self, state, message):
        with self.lock:
            self.job.update(state=state, detail=message)
            if state == "done":
                self.job.update(phase="计算完成", progress=100)

    def worker(self, upload, options, name, run_id):
        try:
            raw = Path(upload.name) if upload else cfg.RAW_DIR
            with TemporaryDirectory(prefix=".working-", dir=self.output) as temp:
                folder = Path(temp) / run_id
                flow.process(raw, options, folder, name, self.update)
                if self.stopping.is_set():
                    raise flow.Cancelled()
                folder.rename(self.output / run_id)
            self.finish("done", "")
        except flow.Cancelled:
            self.finish("cancelled", "本次实验已停止")
        except Exception as exc:
            traceback.print_exc()
            self.finish("error", "实验未完成，" + str(exc))
        finally:
            if upload:
                upload.cleanup()

    def history(self):
        items = []
        for f in sorted(self.output.glob("*/result.json"), reverse=True):
            if not re.fullmatch(RUN, f.parent.name):
                continue
            try:
                r = json.loads(f.read_text("utf-8"))
                items.append(dict(id=f.parent.name, date=r["date"], source=r["source"],
                                  mode=r["mode"], n=len(r["rows"]), ready=r["ready"]))
            except (OSError, ValueError, KeyError):
                continue
        return items


class Handler(BaseHTTPRequestHandler):
    server_version = "CL31"
    timeout = 90

    def log_message(self, *args):
        pass

    def reply(self, code, value, mime="application/json; charset=utf-8", *, name="", compressed=False):
        body = value if isinstance(value, bytes) else flow.dumps(value).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                         "img-src 'self' blob: data:; connect-src 'self'; frame-src 'self' about:; "
                         "frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
        if name:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''"+quote(name))
        if compressed:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        origin = self.server.origin
        if ("http://" + self.headers.get("Host", "") != origin
                or self.headers.get("Origin", origin) != origin
                or self.headers.get("Sec-Fetch-Site") == "cross-site"):
            return False
        if self.command == "GET" and self.path == "/":
            return True
        return self.headers.get("X-Console-Token") == self.server.token

    def do_GET(self):
        try:
            if not self.authorized():
                return self.reply(403, {"error": "请使用启动器打开本机控制台"})
            if self.path == "/":
                return self.reply(200, self.server.home, "text/html; charset=utf-8")
            if self.path == "/api/state":
                return self.reply(200, self.server.snapshot())
            if self.path == "/api/history":
                return self.reply(200, self.server.history())
            match = re.fullmatch(rf"/api/(result|view|tables|offline|figure)/({RUN})(?:/({WINDOW}))?", self.path)
            if not match:
                return self.reply(404, {"error": "未找到资源"})
            action, ident, key = match.groups()
            folder = self.server.output / ident
            meta = (folder / "result.json").read_bytes()
            if action == "result":
                return self.reply(200, meta)
            if action == "tables":
                return self.reply(200, (folder / "结果表.zip").read_bytes(), "application/zip",
                                  name="云层识别结果_"+ident+".zip")
            result = json.loads(meta)
            if key and key not in {r["id"] for r in result["rows"]}:
                raise FileNotFoundError()
            if action == "offline":
                if key:
                    page = flow.offline(folder, result, key).encode()
                else:
                    page = (folder / flow.OFFLINE_NAME).read_bytes()
                return self.reply(200, page, "text/html; charset=utf-8", name=flow.OFFLINE_NAME)
            if not key:
                raise FileNotFoundError()
            if action == "view":
                data = (folder / "views" / (key+".json.gz")).read_bytes()
                return self.reply(200, data, compressed=True)
            with self.server.render:
                from . import plot_diagnostics as charts
                case = flow.read_case(folder, key)["stages"]
                if not case:
                    raise ValueError("该窗口没有可用的四阶段诊断")
                with charts.mpl.rc_context(charts.style()):
                    f = charts.combined_figure(case)
                    try:
                        buf = BytesIO()
                        f.savefig(buf, format="png", dpi=300)
                    finally:
                        charts.plt.close(f)
            return self.reply(200, buf.getvalue(), "image/png", name=key+"_综合诊断.png")
        except FileNotFoundError:
            self.reply(404, {"error": "该次结果不存在或尚未完成"})
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass
        except Exception as exc:
            traceback.print_exc()
            self.reply(500, {"error": "读取结果失败，" + str(exc)})

    def do_POST(self):
        if not self.authorized():
            return self.reply(403, {"error": "会话已失效，请重新打开控制台"})
        if self.path == "/api/cancel":
            with self.server.lock:
                if (self.server.job.get("id") == self.headers.get("X-Run-ID")
                        and self.server.job["state"] == "busy"):
                    self.server.stopping.set()
                else:
                    return self.reply(409, {"error": "当前实验已结束"})
            return self.reply(200, {})
        if self.path == "/api/quit":
            if self.server.snapshot()["state"] == "busy":
                return self.reply(409, {"error": "请先停止运行中的实验"})
            self.reply(200, {})
            self.server.shutdown()
            return
        if self.path != "/api/run":
            return self.reply(404, {"error": "未找到操作"})
        upload = ident = None
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            n = int(self.headers.get("X-Meta-Length", "-1"))
            if not 0 < n <= min(length, META_LIMIT) or length-n > LIMIT:
                raise ValueError("请求大小或清单长度不正确")
            options = json.loads(self.rfile.read(n).decode("utf-8"))
            if not isinstance(options, dict):
                raise ValueError("实验参数无效")
            flow.scope(options)
            if options.get("source") == "project" and length == n:
                name = "项目输入数据"
                files = []
            elif options.get("source") in ("folder", "files"):
                files = check_files(options.get("files"), length - n)
                name = str(options.get("name") or "所选文件夹")[:80]
            else:
                raise ValueError("请选择原始文件或文件夹")
            ident = self.server.reserve(name)
            if files:
                upload = TemporaryDirectory(prefix="cl31-")
                for i, (filename, left) in enumerate(files, 1):
                    self.server.update(0, "接收本地文件", f"{i} / {len(files)} 个文件")
                    with (Path(upload.name)/filename).open("xb") as f:
                        while left:
                            block = self.rfile.read(min(1024*512, left))
                            if not block:
                                raise ValueError("接收中断，请重新选择数据文件夹")
                            f.write(block)
                            left -= len(block)
            threading.Thread(target=self.server.worker, args=(upload, options, name, ident),
                             daemon=False, name="CL31-worker").start()
        except Busy as exc:
            return self.reply(409, {"error": str(exc)})
        except Exception as exc:
            if upload:
                upload.cleanup()
            if ident:
                self.server.finish("cancelled" if isinstance(exc, flow.Cancelled) else "error", str(exc))
            return self.reply(400, {"error": str(exc) or "实验已停止"})
        self.reply(202, {"id": ident})


def serve(output, port=0, auto_open=True):
    with Console(output, port) as app:
        print("本机控制台 " + app.origin + "/", flush=True)
        print(f"实验目录 {app.output}\n按 Ctrl+C 结束服务。", flush=True)
        if auto_open:
            webbrowser.open(app.origin + "/")
        try:
            app.serve_forever(poll_interval=.25)
        except KeyboardInterrupt:
            app.stopping.set()
