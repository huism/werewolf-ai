import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from http.client import HTTPConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from werewolf.agents import ChatModel
from unittest.mock import patch

from werewolf.server import Handler, TableServer, WEB


class MockCompletion(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        view = json.loads(data["messages"][1]["content"])
        self.server.observations.append(view)
        action = {"choice": view["options"][0], "text": "我听完了这一轮的发言。", "reason": "来自模拟服务的依据"}
        result = {"choices": [{"message": {"content": json.dumps(action)}}]}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(result).encode())


class MockFirstNightModel:
    model = "test-model"

    def decide(self, view):
        options = view["options"]
        return {"choice": "save" if "save" in options else options[0], "text": "我先听一轮。",
                "reason": "测试回合"}


class ServerTests(unittest.TestCase):
    @patch.object(Handler, "log_message")
    def test_player_cookie_locks_perspective_and_manual_actions(self, _):
        table = TableServer(0)
        self.serve(table)

        def request(route, state=None, cookie=None, **fields):
            connection = HTTPConnection("127.0.0.1", table.server_port, timeout=5)
            headers = {"Content-Type": "application/json"}
            if cookie:
                headers["Cookie"] = cookie
            body = json.dumps({"id": state["id"], "version": state["version"], **fields}) if state else None
            try:
                connection.request("POST" if state else "GET", "/api/" + route + "?view=all", body, headers)
                result = connection.getresponse()
                return result.status, json.load(result), result.getheader("Set-Cookie")
            finally:
                connection.close()

        _, state, _ = request("game")
        status, state, header = request("new", state, mode="player", players=9)
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", header)
        cookie = header.split(";")[0]
        self.assertEqual(state["mode"], "player")
        seat = state["mySeat"]
        self.assertTrue(state["players"][seat - 1]["role"])
        self.assertEqual(request("game", cookie=cookie)[1], state)
        self.assertFalse(any("role" in p for p in request("game")[1]["players"]))
        self.assertEqual(request("step", state)[0], 403)
        self.assertEqual(request("new", state, mode="spectator")[0], 403)
        # Keep all seats in play through the first dawn to guarantee an actual player turn.
        table.game.model = MockFirstNightModel()
        while not state["pending"]:
            _, state, _ = request("step", state, cookie)
        self.assertEqual(request("step", state, cookie)[1], state)
        self.assertEqual(request("game", cookie=cookie)[1], state)
        self.assertIsNone(request("game")[1]["pending"])
        self.assertEqual(request("action", state, choice=0)[0], 403)
        self.assertEqual(request("action", state, cookie, choice=False)[0], 400)
        previous = state
        choice = state["pending"]["options"][0]
        status, state, _ = request("action", state, cookie, choice=choice, text="我已确认。")
        self.assertEqual((status, state["version"]), (200, previous["version"] + 1))
        self.assertEqual(request("action", previous, cookie, choice=choice)[0], 409)
        self.assertEqual(request("new", state, cookie, mode="spectator")[1]["mode"], "spectator")

    def test_controls_and_icon_symbols_have_distinct_ids(self):
        ids = []

        class Identifiers(HTMLParser):
            def handle_starttag(self, tag, attrs):
                value = dict(attrs).get("id")
                if value:
                    ids.append(value)

        Identifiers().feed((WEB / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(len(ids), len(set(ids)))

    def serve(self, server):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def test_request_diagnostics_omit_raw_client_data_and_exception_text(self):
        table = TableServer(0)
        url = self.serve(table)
        with self.assertLogs("werewolf.server", level="DEBUG") as captured:
            with self.assertRaises(HTTPError) as response:
                urlopen(Request(url + "/private-marker?key=private-marker",
                                headers={"Cookie": "seat=private-marker"}), timeout=5)
            response.exception.close()
            with patch.object(table.game, "snapshot", side_effect=ValueError("private-marker")):
                with self.assertRaises(RemoteDisconnected):
                    urlopen(url + "/api/game", timeout=5)
        output = "\n".join(captured.output)
        self.assertIn("WARNING:werewolf.server:HTTP method=GET route=<unknown> status=404", output)
        self.assertIn("ERROR:werewolf.server:", output)
        self.assertIn("error=ValueError", output)
        self.assertNotIn("private-marker", output)

    def test_spectator_and_model_complete_a_game_over_http(self):
        model_server = ThreadingHTTPServer(("127.0.0.1", 0), MockCompletion)
        model_server.observations = []
        model_url = self.serve(model_server)
        table = TableServer(0, 42, ChatModel(model_url + "/v1", "mock"))
        table_url = self.serve(table)

        def read(path):
            with urlopen(table_url + path, timeout=5) as response:
                return json.load(response)

        def post(route, state, **extra):
            body = json.dumps({"id": state["id"], "version": state["version"], **extra}).encode()
            request = Request(table_url + "/api/" + route, body, {"Content-Type": "application/json"})
            try:
                response = urlopen(request, timeout=5)
            except HTTPError as error:
                response = error
            with response:
                return response.status, json.load(response)

        with patch.object(Handler, "log_message"):
            state = read("/api/game")
            with ThreadPoolExecutor(2) as pool:
                outcomes = list(pool.map(lambda _: post("step", state), range(2)))
            self.assertEqual(sorted(code for code, _ in outcomes), [200, 409])
            self.assertEqual([s["version"] for _, s in outcomes], [1, 1])
            state = read("/api/game")
            self.assertFalse(any(e["private"] for e in state["events"]))
            _, state = post("step", state)
            self.assertTrue(any(e["private"] for e in read("/api/game?view=all")["events"]))
            while not state["winner"]:
                code, state = post("step", state)
                self.assertEqual(code, 200)
                self.assertLess(state["version"], 250)
            self.assertFalse(state["fallback"])
            self.assertEqual({v["seat"] for v in model_server.observations}, set(range(1, 7)))
            for view in model_server.observations:
                profile = table.game.profiles[view["seat"]]
                self.assertEqual(view["persona"]["name"], profile.name)
                self.assertEqual(view["persona"]["evidence_weights"]["对方曾投我"], profile.defense)
                self.assertEqual(view["persona"]["risk"], profile.risk)
                self.assertEqual(view["persona"]["speech_example"], profile.speech)
            self.assertEqual(post("new", state, players=8)[0], 400)
            self.assertEqual(post("new", state, rule="invalid")[0], 400)
            self.assertEqual(read("/api/game")["id"], state["id"])
            code, fresh = post("new", state, seed=42, players=9, rule="city")
            self.assertEqual((code, fresh["version"], fresh["seed"]), (200, 0, 42))
            self.assertNotEqual(fresh["id"], state["id"])
            self.assertEqual((len(fresh["players"]), fresh["config"]["rule"]), (9, "city"))
            self.assertEqual(post("step", state)[0], 409)


if __name__ == "__main__":
    unittest.main()
