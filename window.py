"""Opens the app page (app/index.html) in its own window, without the Claude desktop app.

It serves the page to a browser on this computer and passes messages between the page and the engine (bridge.py), so
this window and the Claude desktop app show the same page and share projects and reviews. Nothing is reachable from
other computers: the server listens on 127.0.0.1 only, and every request needs a key that changes at each start.

Closing the window stops a running review safely; Resume continues it. If only the browser fails, the review goes on
and starting Areopagus again returns to it."""

import sys, hmac, http.client, http.server, json, os, queue, secrets, shutil, socket, subprocess
import threading, time, urllib.parse, webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bridge
from team import Stop, require

PORTS = range(8757, 8787)
STATE = HERE / "client_state"
RETURN = 6  # seconds a closed page has to come back, which it does when it is reloaded
LONELY = 120  # seconds without any page before an engine that does nothing ends
BEAT = 5  # seconds between empty lines that show a lost page
LARGEST = 20_000_000


class Link:
    """What the engine writes into. One page is connected at a time, and the newest one wins."""

    def __init__(self):
        self.lock = threading.Lock()
        self.page = self.lines = None
        self.bye = None
        self.seen = time.monotonic()

    def write(self, text):
        with self.lock:
            if self.lines:
                self.lines.put(text)

    def flush(self):
        pass

    def join(self, page):
        with self.lock:
            if self.lines:
                self.lines.put(None)
            self.page, self.lines, self.bye = page, queue.Queue(), None
            return self.lines

    def leave(self, lines):
        with self.lock:
            if self.lines is lines:
                self.page = self.lines = None
                self.seen = time.monotonic()

    def goodbye(self, page):
        with self.lock:
            if page == self.page or not self.page:
                self.bye = time.monotonic()

    def over(self, working):
        with self.lock:
            now = time.monotonic()
            if self.bye:
                return now - self.bye > RETURN
            return not self.lines and not working and now - self.seen > LONELY


def reveal(path):
    p = Path(path).resolve(strict=True)
    require("Team_Reviews" in p.parts, "Only saved reviews can be shown.")
    if os.name == "nt":
        subprocess.Popen(f'explorer /select,"{p}"')
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p.parent)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # on Windows it would let two programs share one port

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        pass  # a closed window is not an error


class Handler(http.server.BaseHTTPRequestHandler):
    server_version, sys_version = "Areopagus", ""

    def log_message(self, *a):
        pass

    def answer(self, code, text="", kind="text/plain", more=()):
        data = text.encode("utf8")
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.common(more)
        self.wfile.write(data)

    def common(self, more=()):
        for k, v in (
            ("Cache-Control", "no-store"),
            ("Referrer-Policy", "no-referrer"),
            ("X-Content-Type-Options", "nosniff"),
            ("Connection", "close"),
            *more,
        ):
            self.send_header(k, v)
        self.end_headers()
        self.close_connection = True

    def allowed(self, key):
        """The page on this computer only: the right address, the right key and no other website."""
        here = f"127.0.0.1:{self.server.server_port}"
        ok = (
            self.headers.get("Host") == here
            and self.headers.get("Origin", "http://" + here) == "http://" + here
            and hmac.compare_digest(str(key or "").encode(), self.server.key.encode())
        )
        if not ok:
            self.answer(403, "Open Areopagus with start.cmd or start.sh.")
        return ok

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/":
            if self.allowed(urllib.parse.parse_qs(url.query).get("key", [""])[0]):
                self.page()
        elif not self.allowed(self.headers.get("X-Areopagus")):
            pass
        elif url.path == "/events":
            self.events()
        elif url.path == "/state":
            self.answer(200, json.dumps(dict(open=bool(self.server.link.page))), "application/json")
        else:
            self.answer(404, "Not found.")

    def page(self):
        nonce = secrets.token_urlsafe(16)
        settings = json.dumps(dict(key=self.server.key, folder=str(HERE), platform=sys.platform))
        shim = (HERE / "app" / "local.js").read_text("utf8")
        shim = shim.replace('"LOCAL_SETTINGS"', settings.replace("<", "\\u003c"), 1)
        text = (HERE / "app" / "index.html").read_text("utf8")
        text = text.replace('<script type="module">', f'<script type="module" nonce="{nonce}">', 1)
        text = text.replace("<head>", f'<head>\n<script nonce="{nonce}">\n{shim}</script>', 1)
        rules = (
            f"default-src 'none'; script-src 'nonce-{nonce}'; connect-src 'self'; img-src data: blob:; "
            "style-src 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        )
        self.answer(200, text, "text/html", [("Content-Security-Policy", rules)])

    def events(self):
        lines = self.server.link.join(self.headers.get("X-Page"))
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.common()
            while True:
                try:
                    line = lines.get(timeout=BEAT)
                except queue.Empty:
                    line = "\n"
                if line is None:
                    break
                self.wfile.write(line.encode("utf8"))
                self.wfile.flush()
        except OSError:
            pass
        finally:
            self.server.link.leave(lines)

    def do_POST(self):
        if not self.allowed(self.headers.get("X-Areopagus")):
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
            require(0 <= size <= LARGEST, "This message is too long.")
            text = self.rfile.read(size).decode("utf8")
            if self.path == "/send":
                with self.server.turn:  # one message at a time, in order, as the engine expects
                    self.server.bridge.handle(text)
            elif self.path == "/show":
                reveal(text)
            elif self.path == "/bye":
                self.server.link.goodbye(self.headers.get("X-Page"))
            else:
                return self.answer(404, "Not found.")
            self.answer(200)
        except (Stop, OSError, ValueError) as e:
            self.answer(400, str(e) or type(e).__name__)


def serve(ports=PORTS):
    for port in ports:
        try:
            server = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    else:
        raise Stop("No free port was found on this computer.")
    server.key, server.link, server.turn = secrets.token_urlsafe(32), Link(), threading.Lock()
    server.bridge = bridge.Bridge(server.link)
    return server


def address(port, key):
    return f"http://127.0.0.1:{port}/?key={key}"


def browsers():
    """Browsers that can show a page as a window of its own."""
    if os.name == "nt":
        places = [os.environ.get(x) for x in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
        names = (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe")
        found = [Path(p) / n for n in names for p in places if p]
    elif sys.platform == "darwin":
        names = ("Google Chrome", "Microsoft Edge", "Chromium", "Brave Browser")
        found = [Path(f"/Applications/{n}.app/Contents/MacOS/{n}") for n in names]
    else:
        names = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge")
        found = [Path(p) for p in map(shutil.which, names) if p]
    return [p for p in found if p.is_file()]


def show(url):
    for exe in browsers():
        try:
            quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.Popen([str(exe), "--app=" + url, "--window-size=1240,860"], **quiet)
            return
        except OSError:
            continue
    require(webbrowser.open(url), "No browser could be opened. Open this address yourself: " + url)


def waiting_engine():
    """An engine of an earlier window whose browser failed, so that its review can be seen again."""
    for note in sorted(STATE.glob("window_*.json")):
        try:
            x = json.loads(note.read_text("utf8"))
            line = http.client.HTTPConnection("127.0.0.1", int(x["port"]), timeout=2)
            line.request("GET", "/state", headers={"X-Areopagus": x["key"]})
            r = line.getresponse()
            if r.status == 200 and not json.loads(r.read())["open"]:
                return address(x["port"], x["key"])
            gone = r.status != 200
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            gone = True
        if gone:
            try:
                note.unlink()
            except OSError:
                pass
    return None


def main():
    old = waiting_engine()
    if old:
        return show(old)
    server = serve()
    note = STATE / f"window_{server.server_port}.json"
    STATE.mkdir(exist_ok=True)
    note.write_text(json.dumps(dict(port=server.server_port, key=server.key)), "utf8")
    threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.2), daemon=True).start()
    try:
        show(address(server.server_port, server.key))
        while not server.link.over(bool(server.bridge.jobs)):
            time.sleep(0.3)
    except KeyboardInterrupt:
        pass
    finally:
        server.bridge.shutdown()
        server.shutdown()
        try:
            note.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        try:
            import tkinter as tk
            from tkinter import messagebox

            w = tk.Tk()
            w.withdraw()
            messagebox.showerror("Areopagus could not start", str(e) or type(e).__name__)
        except Exception:
            pass
        if sys.stderr:
            print(e, file=sys.stderr)
        sys.exit(1)
