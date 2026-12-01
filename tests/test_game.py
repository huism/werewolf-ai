import json
import unittest
from collections import Counter
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from werewolf.__main__ import model_settings, project_settings
from werewolf.agents import ChatModel, LocalAgent, ModelFailure, PERSONALITIES
from werewolf.game import Game
from werewolf.rules import BOARDS


class Recorder:
    model = "test-model"

    def __init__(self, choose=None):
        self.views = []
        self.choose = choose or (lambda v: v["options"][0])

    def decide(self, view):
        self.views.append(view)
        return {"choice": self.choose(view), "text": "我先听一轮发言。", "reason": f"座位{view['seat']}的测试依据"}


def until(game, upcoming):
    for _ in range(250):
        if game.upcoming == upcoming:
            return
        game.step()
    raise AssertionError(f"未进入 {upcoming}，当前为 {game.phase}")


class GameTests(unittest.TestCase):
    def test_complete_games_and_seed_replay(self):
        winners = set()
        for players in BOARDS:
            for rule in ("city", "edge"):
                for seed in range(250):
                    game = Game(seed, players=players, rule=rule)
                    self.assertCountEqual(game.roles.values(), BOARDS[players])
                    until(game, "end")
                    winners.add(game.winner)
                    state = game.snapshot()
                    self.assertTrue(all(p["role"] for p in state["players"]))
                    game.step()
                    self.assertEqual(game.snapshot(), state)
        self.assertEqual(winners, {"狼人", "好人"})
        a, b = Game(42), Game(42)
        while not a.winner:
            a.step()
            b.step()
        self.assertEqual(a.events, b.events)
        self.assertEqual(a.roles, b.roles)

    def test_private_knowledge_and_simultaneous_ballots(self):
        bot = Recorder()
        game = Game(42, bot)
        until(game, "inspect")
        self.assertTrue(all("role" not in p for p in game.snapshot()["players"]))
        public_night = game.snapshot()["events"]
        self.assertFalse(any(e["private"] for e in public_night))
        self.assertFalse(any("reason" in e or "sealedTarget" in e for e in public_night))
        self.assertTrue(any(e["private"] for e in game.snapshot(True)["events"]))
        while not game.winner:
            game.step()
        for v in bot.views:
            seat, role = v["seat"], v["role"]
            self.assertNotIn("seed", v)
            self.assertTrue(all("role" not in p for p in v["players"]))
            self.assertIn(seat, [p["seat"] for p in v["players"] if p["alive"]])
            self.assertEqual("pack" in v, role == "狼人")
            self.assertEqual("checks" in v, role == "预言家")
            for event in v["history"]:
                self.assertNotIn("reason", event)
                self.assertNotIn("sealedTarget", event)
                if event["private"]:
                    if event["kind"].startswith("hunt"):
                        self.assertEqual(role, "狼人")
                    else:
                        self.assertEqual(event["actor"], seat)
            if v["action"] == "vote" and v["day"] == 1:
                self.assertFalse(any(e["kind"] == "ballot" for e in v["history"]))
                self.assertNotIn(seat, v["options"])
        villagers = [v for v in bot.views if v["role"] == "村民" and v["action"] == "vote"]
        self.assertTrue(villagers)
        self.assertTrue(any(e["kind"] == "speech" for e in villagers[0]["history"]))

    def test_public_and_private_records_through_a_ballot(self):
        game = Game(42)
        until(game, "vote")
        for index in range(len(game.voters)):
            game.step()
            public = game.snapshot()["events"]
            private = game.snapshot(True)["events"]
            self.assertFalse(any("reason" in e or "sealedTarget" in e for e in public))
            self.assertFalse(any(e["kind"] == "ballot" for e in public))
            self.assertEqual(sum(e["kind"] == "lock" for e in public), index + 1)
            self.assertTrue(private[-1]["reason"])
            self.assertNotEqual(private[-1]["sealedTarget"], private[-1]["actor"])
        for index in range(len(game.voters)):
            game.step()
            public = game.snapshot()["events"]
            ballots = [e for e in public if e["kind"] == "ballot"]
            self.assertEqual(len(ballots), index + 1)
            self.assertEqual(game.snapshot(True)["events"][-1]["reason"], game.ballots[index][2])

    def test_win_rules_at_parity_and_empty_factions(self):
        for rule in ("city", "edge"):
            game = Game(8, rule=rule)
            game.roles = {1: "狼人", 2: "狼人", 3: "村民", 4: "女巫"}
            self.assertIsNone(game._outcome({1, 2, 3, 4}))
            for remaining in ({1, 2, 3}, {1, 2, 4}):
                if rule == "city":
                    self.assertIsNone(game._outcome(remaining))
                else:
                    self.assertEqual(game._outcome(remaining)[0], "狼人")
            self.assertEqual(game._outcome({1, 2})[0], "狼人")
            self.assertEqual(game._outcome({3, 4})[0], "好人")

    def test_hunter_can_react_to_attack_and_exile_but_not_poison(self):
        for cause in ("attack", "exile", "poison", "both"):
            game = Game(19, players=9, rule="city")
            hunter = game._living_role("猎人")
            wolf = game._living_role("狼人")
            game.model = Recorder(lambda v: wolf)
            if cause == "exile":
                game.ballots = [(wolf, hunter, "测试依据")]
                game.upcoming = "tally"
            else:
                game.killed = hunter if cause in ("attack", "both") else None
                game.poisoned = hunter if cause in ("poison", "both") else None
                game.upcoming = "dawn"
            game.step()
            self.assertNotIn(hunter, game.alive)
            self.assertEqual(wolf in game.alive, cause in ("poison", "both"))
            self.assertEqual(hunter in game.revealed, cause in ("attack", "exile"))

    def test_dual_night_win_uses_effect_order(self):
        game = Game(0, rule="edge")
        villager = game._living_role("村民")
        wolf = game._living_role("狼人")
        witch = game._living_role("女巫")
        game.alive = {villager, wolf, witch}
        game.killed, game.poisoned = villager, wolf
        game.upcoming = "dawn"
        game.step()
        self.assertEqual(game.alive, {witch})
        self.assertEqual(game.winner, "狼人")

    def test_antidote_and_simultaneous_night_resolution(self):
        def choose(view):
            if view["action"] == "hunt":
                return witch
            if view["action"] == "witch":
                return "save" if "save" in view["options"] else f"poison:{wolf}"
            return view["options"][0]

        bot = Recorder(choose)
        game = Game(1, bot)
        witch = next(s for s, role in game.roles.items() if role == "女巫")
        wolf = next(s for s, role in game.roles.items() if role == "狼人")
        until(game, "dawn")
        self.assertIsNone(game.killed)
        self.assertFalse(game.antidote)
        game.upcoming = "night"
        until(game, "dawn")
        view = bot.views[-1]
        self.assertNotIn("victim", view)
        self.assertNotIn("save", view["options"])
        self.assertFalse(game.poison)
        self.assertTrue({witch, wolf} <= game.alive)
        game.step()
        self.assertFalse({witch, wolf} & game.alive)

    def test_runoff_and_second_tie(self):
        bot = Recorder(lambda v: 2 if v["seat"] in (1, 3, 4) else 1)
        game = Game(3, bot)
        game._prepare_vote([])
        until(game, "runoff")
        self.assertEqual(game.tied, [1, 2])
        self.assertEqual(game.upcoming, "runoff")
        bot.views.clear()
        until(game, "night")
        self.assertEqual({v["seat"] for v in bot.views}, {3, 4, 5, 6})
        self.assertTrue(all(v["options"] == [1, 2] for v in bot.views))
        self.assertEqual(len(game.alive), 6)
        self.assertEqual(game.upcoming, "night")

    def test_project_model_settings_and_environment_override(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env").write_text(
                '# 本地模型\nWEREWOLF_BASE_URL=http://localhost:11434/v1\n'
                'WEREWOLF_MODEL="example-model"\nWEREWOLF_API_KEY=test=only\n'
                'WEREWOLF_LOG_LEVEL=WARNING\nWEREWOLF_LOG_FILE="logs/game.log"\n',
                encoding="utf-8-sig",
            )
            with patch("werewolf.__main__.__file__", str(root / "werewolf" / "__main__.py")), \
                    patch.dict("os.environ", {"WEREWOLF_MODEL": "override"}, clear=True):
                self.assertEqual(model_settings(), {
                    "WEREWOLF_BASE_URL": "http://localhost:11434/v1",
                    "WEREWOLF_MODEL": "override", "WEREWOLF_API_KEY": "test=only",
                })
                self.assertEqual(project_settings()["WEREWOLF_LOG_LEVEL"], "WARNING")
                self.assertEqual(project_settings()["WEREWOLF_LOG_FILE"], "logs/game.log")

    def test_chat_requests_constrain_each_action_to_legal_options(self):
        model = ChatModel("http://localhost:1234/v1", "deployment/any-name:v2")
        for action, options in (("speak", [0, 2]), ("vote", [2, 3]), ("witch", ["pass", "save"])):
            result = {"choice": options[0], "reason": "测试依据"}
            if action == "speak":
                result["text"] = "测试发言"
            envelope = {"choices": [{"message": {"content": json.dumps(result)}}]}
            with patch("werewolf.agents.urlopen", return_value=BytesIO(json.dumps(envelope).encode())) as post:
                self.assertEqual(model.decide({"action": action, "options": options}), result)
                payload = json.loads(post.call_args.args[0].data)
                self.assertEqual(set(payload), {"messages", "model", "reasoning_effort", "response_format"})
                self.assertEqual(payload["model"], "deployment/any-name:v2")
                schema = payload["response_format"]["json_schema"]["schema"]
                self.assertEqual(schema["properties"]["choice"]["enum"], options)
                self.assertEqual(set(schema["required"]), set(result))

    def test_chat_uses_the_optional_fields_accepted_by_the_endpoint(self):
        for rejected in ((400,), (422, 400)):
            with self.subTest(rejected=rejected):
                model = ChatModel("http://localhost:1234/v1", "custom-alias")
                errors = [HTTPError(model.url, status, "Unsupported parameter", {}, None) for status in rejected]
                move = {"choice": 2, "reason": "已公开的选票指向2号。"}
                body = json.dumps({"choices": [{"message": {"content": json.dumps(move)}}]}).encode()
                view = {"action": "vote", "options": [2, 3]}
                with patch("werewolf.agents.urlopen", side_effect=[*errors, BytesIO(body), BytesIO(body)]) as post:
                    self.assertEqual(model.decide(view), move)
                    self.assertEqual(model.decide(view), move)
                requests = [json.loads(call.args[0].data) for call in post.call_args_list]
                expected = requests[0].copy()
                for index, field in enumerate(("reasoning_effort", "response_format")[:len(errors)], 1):
                    del expected[field]
                    self.assertEqual(requests[index], expected)
                self.assertEqual(requests[-1], expected)

    def test_chat_protocol_and_invalid_reply_fallback(self):
        model = ChatModel("http://localhost:1234/v1", "test-model")
        view = {"action": "speak", "options": [0, 1]}
        def reply(data):
            content = json.dumps({"choices": [{"message": {"content": data}}]})
            return BytesIO(content.encode())
        with patch("werewolf.agents.urlopen", return_value=reply('{"choice":1,"text":"测试","reason":"发言记录"}')) as post:
            self.assertEqual(model.decide(view), {"choice": 1, "text": "测试", "reason": "发言记录"})
            request = post.call_args.args[0]
            self.assertEqual(request.full_url, "http://localhost:1234/v1/chat/completions")
            self.assertEqual(json.loads(json.loads(request.data)["messages"][1]["content"]), view)
        with patch("werewolf.agents.urlopen", return_value=reply('{"choice":true,"text":"测试"}')):
            with self.assertRaises(ModelFailure):
                model.decide(view)
        game = Game(42, model)
        with patch("werewolf.agents.urlopen", return_value=reply("bad JSON")) as post, \
                self.assertLogs("werewolf.game", level="WARNING") as captured:
            while not game.winner:
                game.step()
            self.assertEqual(post.call_count, 1)
        self.assertEqual(len(captured.records), 1)
        self.assertIn("cause=JSONDecodeError", captured.output[0])
        self.assertNotIn("bad JSON", captured.output[0])
        self.assertTrue(game.snapshot()["fallback"])
        self.assertEqual(Counter(e["kind"] for e in game.snapshot(True)["events"])["service"], 1)

    def test_personalities_are_dealt_and_change_votes_with_the_same_evidence(self):
        first = Game(9, players=9)
        self.assertEqual(first.profiles, Game(9, players=9).profiles)
        self.assertEqual(len(set(first.profiles.values())), 9)
        self.assertNotEqual(first.profiles, Game(10, players=9).profiles)
        profiles = {p.name: p for p in PERSONALITIES}
        view = {"action": "vote", "options": [2, 3], "day": 2, "players": first._players(),
                "history": [{"kind": "speech", "actor": s, "target": 2, "text": "我点2号。", "day": 1}
                            for s in (4, 5, 6)] +
                           [{"kind": "ballot", "actor": 3, "target": 1, "day": 1}]}
        for style, expected in (("合议型", 2), ("反击型", 3)):
            agent = LocalAgent(1, 22, profiles[style])
            vote = agent.decide(view)
            self.assertEqual(vote["choice"], expected)
            self.assertIn(style, vote["reason"])
            self.assertIn(str(expected), agent.decide({**view, "action": "speak"})["text"])

            recorder = Recorder()
            game = Game(9, recorder)
            game.profiles[1] = profiles[style]
            game.agents[1] = agent
            for event in view["history"]:
                game._emit(event["kind"], event.get("text", ""), actor=event["actor"], target=event["target"])
            game._prepare_vote([])
            game.step()
            evidence = recorder.views[0]["public_evidence"]
            self.assertEqual(max(evidence, key=lambda row: row["total"])["seat"], expected)
            self.assertEqual(recorder.views[0]["persona_priority"], [expected])
            self.assertEqual(recorder.views[0]["persona"]["name"], style)

    def test_player_turns_pause_validate_and_resume_for_all_roles(self):
        actions, roles = set(), set()
        for seed in range(90):
            game = Game(seed, players=9, human=True)
            seat = game.human
            roles.add(game.roles[seat])
            for _ in range(240):
                if game.winner:
                    break
                game.step()
                if not game.pending:
                    continue
                view = game.snapshot(True, participant=True)
                self.assertIsNone(view["seed"])
                self.assertFalse(any(e.get("reason") for e in view["events"] if e["actor"] != seat))
                self.assertTrue(all("role" not in p or p["seat"] in game.revealed or p["seat"] == seat or
                                    (game.roles[seat] == "狼人" and p["role"] == "狼人") for p in view["players"]))
                for public_event in game.snapshot(True)["events"]:
                    self.assertFalse(public_event["private"] or "reason" in public_event or "sealedTarget" in public_event)
                self.assertIsNone(game.snapshot(True)["pending"])
                game.step()
                self.assertEqual(view, game.snapshot(True, participant=True))
                with self.assertRaises(ValueError):
                    game.submit(False)
                action = game.pending["action"]
                actions.add(action)
                choice = game.pending["options"][-1]
                if action == "speak":
                    with self.assertRaises(ValueError):
                        game.submit(choice, " ")
                self.assertEqual(view, game.snapshot(True, participant=True))
                game.submit(choice, "我想再听听大家的看法。", "本人的选择")
                self.assertIsNone(game.pending)
                with self.assertRaises(ValueError):
                    game.submit(choice)
            self.assertTrue(game.winner)
        self.assertEqual(roles, {"狼人", "预言家", "女巫", "村民", "猎人"})
        self.assertEqual(actions, {"hunt", "inspect", "witch", "speak", "vote", "shot"})


if __name__ == "__main__":
    unittest.main()
