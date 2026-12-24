import base64
import ctypes
import html
import io
import os
import re
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
from urllib.parse import quote, unquote

import qrcode
import qrcode.image.svg
import webview

TOKEN = secrets.token_urlsafe(8)  # без него чужой в сети не откроет страницу
ADMIN = secrets.token_urlsafe(16)  # только для окна на этом ПК
SHARE = tempfile.mkdtemp()
HERE = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
files = {}  # номер -> путь; номера не меняются при удалении
ids = count()
ICONS = {"🖼": "jpg jpeg png gif webp heic bmp", "🎬": "mp4 mov avi mkv webm",
         "🎵": "mp3 wav flac ogg m4a", "📦": "zip rar 7z apk",
         "📝": "doc docx txt pdf xls xlsx ppt pptx"}


INBOX = os.path.join(os.path.expanduser("~"), "Downloads", "QRShare")

UPLOAD = """<label>📤 Отправить на ПК<input type="file" id="pick" multiple hidden></label>
<p id="state"></p>
<script>
pick.onchange = async () => {
  const list = [...pick.files];
  let ok = 0;
  for (const [n, file] of list.entries()) {
    await new Promise(done => {
      const x = new XMLHttpRequest();
      x.open("POST", location.pathname.replace(/\\/$/, "") + "/up/" + encodeURIComponent(file.name));
      x.upload.onprogress = e => state.textContent =
        `${n + 1} из ${list.length}: ${Math.round(e.loaded / e.total * 100)}%`;
      x.onload = () => { if (x.status == 200) ok++; done(); };
      x.onerror = done;
      x.send(file);
    });
  }
  state.textContent = `Отправлено: ${ok} из ${list.length}`;
  pick.value = "";
};
</script>"""


def free_path(name, folder=INBOX):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ") or "file"
    stem, ext = os.path.splitext(name)
    path, n = os.path.join(folder, name), 1
    while os.path.exists(path):
        path, n = os.path.join(folder, f"{stem} ({n}){ext}"), n + 1
    return path


def qr_svg(text):  # SVG не требует библиотеки Pillow
    buf = io.BytesIO()
    qrcode.make(text, image_factory=qrcode.image.svg.SvgPathFillImage, border=3).save(buf)
    return buf.getvalue()


def icon(path):
    ext = path.rsplit(".", 1)[-1].lower()
    return next((i for i, e in ICONS.items() if ext in e.split()), "📄")


def size(path):
    try:
        n = os.path.getsize(path)
    except OSError:
        return "?"
    for unit in ("Б", "КБ", "МБ"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} ГБ"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def head(self, kind, length, extra=()):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(length))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()

    def do_GET(self):
        parts = self.path.strip("/").split("/")
        if parts == [ADMIN] and self.client_address[0] == "127.0.0.1":
            with open(os.path.join(HERE, "ui.html"), "rb") as f:
                body = f.read()
            self.head("text/html; charset=utf-8", len(body))
            return self.wfile.write(body)
        if parts == [ADMIN, "qr"] and self.client_address[0] == "127.0.0.1":
            body = qr_svg(url)
            self.head("image/svg+xml", len(body))
            return self.wfile.write(body)
        if parts[0] != TOKEN:
            return self.send_error(404)
        if len(parts) == 1:
            return self.send_list()
        try:
            path = files[int(parts[1])]
            f = open(path, "rb")
        except (ValueError, KeyError, OSError):
            return self.send_error(404)
        with f:
            self.head("application/octet-stream", os.fstat(f.fileno()).st_size,
                      [("Content-Disposition",
                        "attachment; filename*=UTF-8''" + quote(os.path.basename(path)))])
            try:
                shutil.copyfileobj(f, self.wfile)
            except ConnectionError:
                pass

    def do_POST(self):
        parts = self.path.strip("/").split("/")
        own = parts[:2] == [ADMIN, "add"] and self.client_address[0] == "127.0.0.1"
        if len(parts) != 3 or not (own or parts[:2] == [TOKEN, "up"]):
            return self.send_error(404)
        folder = SHARE if own else INBOX
        temp = os.path.join(folder, secrets.token_hex(8) + ".part")
        try:
            left = int(self.headers["Content-Length"])
            os.makedirs(folder, exist_ok=True)
            with open(temp, "wb") as f:
                while left > 0:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        raise ConnectionError("передача прервана")
                    f.write(chunk)
                    left -= len(chunk)
            path = free_path(unquote(parts[2]), folder)
            os.replace(temp, path)
            if own:
                files[next(ids)] = path
        except (OSError, ValueError, TypeError):
            if os.path.exists(temp):
                os.remove(temp)
            return self.send_error(500)
        self.head("text/plain", 0)

    def send_list(self):
        links = "".join(
            f'<a href="/{TOKEN}/{i}">{icon(p)} {html.escape(os.path.basename(p))}'
            f'<small>{size(p)}</small></a>'
            for i, p in list(files.items())) or "<p>Файлов пока нет</p>"
        body = ('<!doctype html><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                '<style>body{font:17px system-ui,sans-serif;margin:0;padding:24px 16px;'
                'min-height:100vh;color:#fff;background:linear-gradient(160deg,#8f7bff,'
                '#1d3bff 30%,#04043a 70%)}a,label{display:block;padding:18px;margin:12px 0;'
                'color:inherit;text-decoration:none;word-break:break-all;border-radius:22px;'
                'background:#ffffff1c;border:1px solid #ffffff55;text-align:center;'
                'box-shadow:inset 1px 1px 1px #fff9,0 8px 24px #0006;backdrop-filter:blur(20px)}'
                'small{display:block;opacity:.6}</style>'
                + UPLOAD +
                '<h2>Файлы с ПК</h2>' + links).encode("utf-8")
        self.head("text/html; charset=utf-8", len(body))
        self.wfile.write(body)


def local_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("8.8.8.8", 80))  # данные не отправляются
            return s.getsockname()[0]
        except OSError:
            return socket.gethostbyname(socket.gethostname())


server = ThreadingHTTPServer(("0.0.0.0", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = f"http://{local_ip()}:{server.server_port}/{TOKEN}"

NOTES = os.path.join(os.path.expanduser("~"), ".qrshare_notes.txt")


class Api:
    def files(self):
        return [[i, f"{icon(p)} {os.path.basename(p)} · {size(p)}"] for i, p in list(files.items())]

    def remove(self, i):
        files.pop(i, None)
        return self.files()

    def clear(self):
        files.clear()
        return []

    def get(self, key):
        try:
            with open(os.path.join(os.path.expanduser("~"), ".qrshare_" + key), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def put(self, key, value):
        with open(os.path.join(os.path.expanduser("~"), ".qrshare_" + key), "w", encoding="utf-8") as f:
            f.write(value)

    def qr(self, text=None):
        return "data:image/svg+xml;base64," + base64.b64encode(qr_svg(text or url)).decode()

    def site(self, name):
        sites = {"sc": "https://soundcloud.com", "sp": "https://open.spotify.com",
                 "yt": "https://music.youtube.com", "dz": "https://www.deezer.com",
                 "do": "https://dotify.fun", "li": "https://tryliner.fun"}
        webbrowser.open(sites[name])

    def shot(self):
        from PIL import ImageGrab
        window.minimize()  # чтобы программа не попала на снимок
        try:
            time.sleep(0.7)
            path = free_path(time.strftime("скриншот %H-%M-%S.png"), SHARE)
            ImageGrab.grab().save(path)
            files[next(ids)] = path
        finally:
            window.restore()

    def inbox(self):
        os.makedirs(INBOX, exist_ok=True)
        os.startfile(INBOX)

    def load(self):
        try:
            with open(NOTES, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def save(self, text):
        with open(NOTES, "w", encoding="utf-8") as f:
            f.write(text)

    def minimize(self):
        window.minimize()

    def close(self):
        window.destroy()


def round_corners():
    try:  # Windows 11
        hwnd = ctypes.windll.user32.FindWindowW(None, "QR Share")
        value = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(value), 4)
    except (AttributeError, OSError):
        pass


window = webview.create_window("QR Share", f"http://127.0.0.1:{server.server_port}/{ADMIN}",
                               js_api=Api(), width=780, height=660, resizable=False,
                               frameless=True, easy_drag=False)
window.events.shown += round_corners
webview.start()
shutil.rmtree(SHARE, ignore_errors=True)
