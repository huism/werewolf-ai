"""One local table shared by the command line and the spectator console."""

import json
import logging
import secrets
import sys
import traceback
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from .game import Game

logger = logging.getLogger(__name__)

WEB = Path(__file__).with_name("web")
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"), "/village.webp": ("village.webp", "image/webp")}


class TableServer(ThreadingHTTPServer):
    def __init__(self, port, seed=None, model=None, players=6, rule=None):
        self.lock = Lock()
        self.model = model
        self.seat_token = None
        self.game = Game(seed, model, players, rule)
        super().__init__(("127.0.0.1", port), Handler)

    def handle_error(self, request, client_address):
        kind, _, tb = sys.exc_info()
        frame = traceback.extract_tb(tb)[-1]
        logger.error("处理请求时发生异常 game=%s error=%s location=%s:%d (%s)", self.game.id,
                     kind.__name__, Path(frame.filename).name, frame.lineno, frame.name)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # The base handler includes raw request lines in some error messages.
        # log_request below records access using only known methods and routes.
        pass

    def log_request(self, code="-", size="-"):
        try:
            status = int(code)
        except (TypeError, ValueError):
            status = 0
        route = getattr(self, "path", "").partition("?")[0]
        if route not in ASSETS and route not in ("/api/game", "/api/step", "/api/action", "/api/new"):
            route = "<unknown>"
        method = self.command if self.command in ("GET", "POST") else "<unknown>"
        level = logging.DEBUG
        if status >= 500:
            level = logging.ERROR
        elif status >= 400 and status != 409:
            level = logging.WARNING
        logger.log(level, "HTTP method=%s route=%s status=%d", method, route, status)

    def _send(self, data, mime, status=200, cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store" if mime.startswith("application/json") else "no-cache")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (ConnectionResetError, BrokenPipeError):
            pass

    def _json(self, value, status=200, cookie=None):
        self._send(json.dumps(value, ensure_ascii=False).encode(), "application/json; charset=utf-8", status, cookie)

    def _has_seat(self):
        token = self.server.seat_token
        if not token:
            return False
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except CookieError:
            return False
        item = jar.get(f"werewolf_seat_{self.server.server_port}")
        return item is not None and secrets.compare_digest(item.value.encode(), token.encode())

    def _omniscient(self):
        return parse_qs(urlsplit(self.path).query).get("view") == ["all"]

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/game":
            with self.server.lock:
                state = self.server.game.snapshot(self._omniscient(), participant=self._has_seat())
            self._json(state)
        elif path in ASSETS:
            name, mime = ASSETS[path]
            self._send((WEB / name).read_bytes(), mime)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        route = urlsplit(self.path).path
        if route not in ("/api/step", "/api/new", "/api/action"):
            return self.send_error(HTTPStatus.NOT_FOUND)
        if self.headers.get_content_type() != "application/json":
            return self._json({"error": "请求需要 JSON 格式。"}, 415)
        host = self.headers.get("Host", "")
        port = self.server.server_port
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}") or self.headers.get(
            "Origin", f"http://{host}"
        ) != f"http://{host}":
            return self._json({"error": "请从本机观战台操作。"}, 403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise ValueError()
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError()
            seed = body.get("seed")
            if seed is not None and (type(seed) is not int or not 0 <= seed < 2**32):
                raise ValueError()
        except (ValueError, UnicodeError):
            return self._json({"error": "无效的请求或种子。"}, 400)
        with self.server.lock:
            game = self.server.game
            participant = self._has_seat()
            cookie = None
            if game.human and not participant and not (route == "/api/new" and game.winner):
                return self._json({"error": "这张桌的操作由入座玩家确认。"}, 403)
            if body.get("id") != game.id or body.get("version") != game.version:
                state, status = game.snapshot(self._omniscient(), participant=participant), 409
            else:
                if route == "/api/new":
                    players = body.get("players", game.config["players"])
                    default = game.config["rule"] if players == game.config["players"] else None
                    mode = body.get("mode", "spectator")
                    if mode not in ("spectator", "player"):
                        return self._json({"error": "请选择观战或亲自入座。"}, 400)
                    participant = mode == "player"
                    if participant and seed is not None:
                        return self._json({"error": "玩家局由裁判随机发牌。"}, 400)
                    try:
                        self.server.game = Game(seed, self.server.model, players, body.get("rule", default), participant)
                    except ValueError as exc:
                        return self._json({"error": str(exc)}, 400)
                    self.server.seat_token = secrets.token_urlsafe(32) if participant else None
                    cookie = (f"werewolf_seat_{port}={self.server.seat_token or ''}; Path=/api/; "
                              f"HttpOnly; SameSite=Strict; Max-Age={86400 * 30 if participant else 0}")
                elif route == "/api/action":
                    if not participant:
                        return self._json({"error": "请先入座。"}, 403)
                    try:
                        game.submit(body.get("choice"), body.get("text"), body.get("reason"))
                    except ValueError as exc:
                        return self._json({"error": str(exc)}, 400)
                else:
                    game.step()
                state, status = self.server.game.snapshot(self._omniscient(), participant=participant), 200
        self._json(state, status, cookie)
