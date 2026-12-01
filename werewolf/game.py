import logging
import random
import secrets
from collections import Counter
from uuid import uuid4

from .agents import LocalAgent, ModelFailure, NAMES, PERSONALITIES
from .rules import BOARDS, DEFAULT_RULE, RULES, table_config

logger = logging.getLogger(__name__)


ROLES = BOARDS[6]
PHASES = {"ready": "准备就绪", "night": "入夜", "hunt": "狼队协商", "inspect": "预言家环节",
          "witch": "女巫环节", "dawn": "黎明公告", "speech": "圆桌发言", "vote": "投票封存",
          "runoff": "加投封存", "reveal": "逐席开票", "tally": "放逐结算", "end": "终局揭晓"}
NEXT = {**PHASES, "night": "进入黑夜", "dawn": "公布夜讯", "end": "对局结束"}


class Game:
    def __init__(self, seed=None, model=None, players=6, rule=None, human=False):
        self.config = table_config(players, rule)
        self.id = uuid4().hex
        self.seed = seed if seed is not None else secrets.randbelow(2**32)
        self.rng = random.Random(self.seed)
        roles = BOARDS[players].copy()
        self.rng.shuffle(roles)
        self.roles = dict(enumerate(roles, 1))
        self.alive = set(self.roles)
        self.profiles = dict(zip(self.roles, self.rng.sample(PERSONALITIES, players)))
        self.agents = {s: LocalAgent(s, self.rng.getrandbits(64), self.profiles[s]) for s in self.roles}
        self.human = self.rng.choice(list(self.roles)) if human else None
        self.pending = None
        self._turn = None
        self.model = model
        self.fallback = False
        self.day = self.version = 0
        self.phase, self.upcoming = "ready", "night"
        self.progress = "身份牌已发放"
        self.winner = None
        self.checks = {}
        self.antidote = self.poison = True
        self.speakers = []
        self.tied = []
        self.events = []
        # Observer notes are stored outside all public and seat-specific histories.
        self.notes = {}
        self.revealed = set()
        self._emit("setup", f"{players}位玩家已就座，本局采用{self.config['name']}规则。")
        logger.info("对局开始 game=%s players=%d rule=%s mode=%s engine=%s", self.id, players,
                    self.config["rule"], "player" if human else "spectator", "model" if model else "local")

    def _emit(self, kind, text, *, audience=None, actor=None, target=None, reason=None, sealed=None):
        event = {"kind": kind, "text": text, "day": self.day, "phase": self.phase, "step": self.version,
                 "actor": actor, "target": target, "private": audience is not None}
        if reason or sealed is not None:
            note = {"reason": reason} if reason else {}
            if sealed is not None:
                note["sealedTarget"] = sealed
            self.notes[len(self.events)] = note
        self.events.append((audience, event))

    def _players(self):
        return [{"seat": s, "name": NAMES[s - 1], "alive": s in self.alive,
                 "personality": self.profiles[s].name, "approach": self.profiles[s].approach}
                for s in self.roles]

    def _ask(self, seat, action, options, **details):
        role = self.roles[seat]
        if seat == self.human:
            return (yield {"action": action, "options": list(options), **details})
        profile = self.profiles[seat]
        view = {"seat": seat, "role": role, "persona": profile.observation(), "table": self.config.copy(),
                "day": self.day, "action": action, "options": options, "players": self._players(),
                "history": [dict(event) for audience, event in self.events
                            if audience is None or seat in audience], **details}
        if role == "狼人":
            view["pack"] = [s for s in self.roles if self.roles[s] == role]
        elif role == "预言家":
            view["checks"] = self.checks.copy()
        if self.model and not self.fallback:
            clues = self.agents[seat].public_evidence(view)
            view["public_evidence"] = [
                {"seat": candidate, "total": round(sum(signals.values()), 3), "signals": signals}
                for candidate, signals in clues.items() if signals
            ]
            view["public_evidence"].sort(key=lambda row: row["total"], reverse=True)
            if action in ("vote", "speak"):
                eligible = [row for row in view["public_evidence"] if row["seat"] in options]
                view["persona_priority"] = [
                    row["seat"] for row in eligible if row["total"] == eligible[0]["total"]
                ]
            try:
                return self.model.decide(view)
            except ModelFailure as exc:
                self.fallback = True
                cause = exc.__cause__ or exc
                logger.warning("模型决策失败，本局改用本地策略 game=%s step=%d cause=%s http_status=%s",
                               self.id, self.version, type(cause).__name__, getattr(cause, "code", "-"))
                self._emit("service", f"{exc}，本局后续由本地策略接管。", audience=())
        return self.agents[seat].decide(view)

    def _living_role(self, role):
        return next((s for s in sorted(self.alive) if self.roles[s] == role), None)

    def _night(self):
        self.day += 1
        logger.info("进入夜间 game=%s day=%d", self.id, self.day)
        self.progress = "全桌闭眼"
        self.night_wolves = sorted(s for s in self.alive if self.roles[s] == "狼人")
        self.hunt_slot = 0
        self.proposals = []
        self.killed = self.poisoned = None
        self._emit("night", "天黑请闭眼。裁判开始依次唤醒夜间角色。")
        self.upcoming = "hunt"

    def _hunt(self):
        self.hunt_slot += 1
        slots = self.config["roles"]["狼人"]
        self.progress = f"狼队协商 {self.hunt_slot} / {slots}"
        self._emit("cue", self.progress)
        # Keep the same number of public cues even after a hidden role dies.
        if self.hunt_slot <= len(self.night_wolves):
            wolf = self.night_wolves[self.hunt_slot - 1]
            prey = sorted(self.alive.difference(self.night_wolves))
            move = yield from self._ask(wolf, "hunt", prey)
            pick = move["choice"]
            self.proposals.append(pick)
            self._emit("hunt", f"{wolf}号提议袭击{pick}号。", audience=self.night_wolves,
                       actor=wolf, target=pick, reason=move["reason"])
        if self.hunt_slot == slots:
            counts = Counter(self.proposals)
            highest = max(counts.values())
            self.killed = self.rng.choice(sorted(s for s, n in counts.items() if n == highest))
            self._emit("hunt_result", f"狼队选定了{self.killed}号。", audience=self.night_wolves, target=self.killed)
            self.upcoming = "inspect"

    def _inspect(self):
        self.progress = "裁判发出查验指令"
        self._emit("cue", "预言家请睁眼，选择查验对象。")
        seer = self._living_role("预言家")
        candidates = sorted(self.alive.difference({seer}, self.checks))
        if seer and candidates:
            move = yield from self._ask(seer, "inspect", candidates)
            pick = move["choice"]
            self.checks[pick] = self.roles[pick] == "狼人"
            result = "狼人" if self.checks[pick] else "好人"
            self._emit("inspect", f"{seer}号查验{pick}号，结果为{result}。", audience=(seer,),
                       actor=seer, target=pick, reason=move["reason"])
        self.upcoming = "witch"

    def _witch(self):
        self.progress = "裁判发出用药指令"
        self._emit("cue", "女巫请睁眼，决定是否用药。")
        witch = self._living_role("女巫")
        if witch:
            options = ["pass"]
            if self.antidote and (self.killed != witch or self.day == 1):
                options.append("save")
            if self.poison:
                options.extend(f"poison:{s}" for s in sorted(self.alive - {witch}))
            context = {"antidote": self.antidote, "poison": self.poison}
            if self.antidote:
                context["victim"] = self.killed
                self._emit("witch_info", f"今晚{self.killed}号遭到袭击。", audience=(witch,),
                           actor=witch, target=self.killed)
            move = yield from self._ask(witch, "witch", options, **context)
            pick = move["choice"]
            if pick == "save":
                report = f"女巫使用解药，救下{self.killed}号。"
                self.killed = None
                self.antidote = False
            elif pick.startswith("poison:"):
                self.poisoned = int(pick.split(":")[1])
                self.poison = False
                report = f"女巫对{self.poisoned}号使用了毒药。"
            else:
                report = "女巫没有使用药水。"
            self._emit("witch", report, audience=(witch,), actor=witch, reason=move["reason"])
        self.upcoming = "dawn"

    def _outcome(self, living):
        roles = {self.roles[s] for s in living}
        if "狼人" not in roles:
            return "好人", "所有狼人均已出局"
        if self.config["rule"] == "city":
            if roles == {"狼人"}:
                return "狼人", "所有好人均已出局"
        elif "村民" not in roles:
            return "狼人", "所有村民均已出局"
        elif not roles.difference({"狼人", "村民"}):
            return "狼人", "所有神职均已出局"
        return None

    def _check_win(self, earlier=None):
        outcome = earlier or self._outcome(self.alive)
        if not outcome:
            return False
        self.winner, reason = outcome
        self.phase = self.upcoming = "end"
        self.progress = reason
        self._emit("result", f"{reason}，{self.winner}阵营获胜。")
        logger.info("对局结束 game=%s day=%d step=%d winner=%s", self.id, self.day, self.version, self.winner)
        return True

    def _hunter_skill(self, eliminated):
        if eliminated is None or self.roles[eliminated] != "猎人":
            return
        move = yield from self._ask(eliminated, "shot", [0, *sorted(self.alive)])
        pick = move["choice"]
        if pick:
            self.revealed.add(eliminated)
            self.alive.remove(pick)
            self._emit("shot", f"{eliminated}号亮出猎人身份，发动技能带走{pick}号。",
                       actor=eliminated, target=pick, reason=move["reason"])
            self._check_win()
        else:
            self._emit("shot", f"{eliminated}号放弃发动猎人技能。", actor=eliminated,
                       audience=(eliminated,), reason=move["reason"])

    def _dawn(self):
        casualties = {s for s in (self.killed, self.poisoned) if s is not None}
        # Announce deaths together. If both factions meet their condition on the same
        # night, the first winning effect in night order (attack before poison) prevails.
        earlier = self._outcome(self.alive - {self.killed}) if self.killed is not None else None
        self.alive.difference_update(casualties)
        names = "、".join(f"{s}号" for s in sorted(casualties))
        self.progress = f"昨夜{names}出局" if names else "昨夜是平安夜"
        self._emit("dawn", f"天亮了，{self.progress}。")
        if self._check_win(earlier):
            return
        if self.killed != self.poisoned:
            yield from self._hunter_skill(self.killed)
        if not self.winner:
            living = sorted(self.alive)
            start = self.rng.randrange(len(living))
            self.speakers = living[start:] + living[:start]
            self.upcoming = "speech"

    def _speech(self):
        seat = self.speakers.pop(0)
        response = yield from self._ask(seat, "speak", [0, *sorted(self.alive - {seat})])
        self._emit("speech", response["text"], actor=seat, target=response["choice"] or None,
                   reason=response["reason"])
        self.progress = f"{seat}号发言 · {len(self.alive) - len(self.speakers)} / {len(self.alive)}"
        if not self.speakers:
            self._prepare_vote([])

    def _prepare_vote(self, tied):
        self.tied = tied
        self.voters = sorted(self.alive.difference(tied))
        self.ballots = []
        self.opened = 0
        self.upcoming = "runoff" if tied else "vote"

    def _vote(self):
        seat = self.voters[len(self.ballots)]
        candidates = set(self.tied) if self.tied else self.alive
        move = yield from self._ask(seat, "vote", sorted(candidates - {seat}))
        self.ballots.append((seat, move["choice"], move["reason"]))
        label = "加投" if self.tied else "投票"
        self.progress = f"{label}已封存 {len(self.ballots)} / {len(self.voters)}"
        self._emit("lock", f"{seat}号已封票。", actor=seat, sealed=move["choice"], reason=move["reason"])
        if len(self.ballots) == len(self.voters):
            self.upcoming = "reveal"

    def _reveal(self):
        seat, pick, reason = self.ballots[self.opened]
        self.opened += 1
        self.progress = f"已开票 {self.opened} / {len(self.ballots)}"
        self._emit("ballot", f"{seat}号投给{pick}号。", actor=seat, target=pick, reason=reason)
        if self.opened == len(self.ballots):
            self.upcoming = "tally"

    def _tally(self):
        counts = Counter(pick for _, pick, _ in self.ballots)
        high = max(counts.values())
        leaders = sorted(s for s, n in counts.items() if n == high)
        self.upcoming = "night"
        self.progress = "本次计票完成"
        if len(leaders) == 1:
            out = leaders[0]
            self.alive.remove(out)
            self._emit("exile", f"{out}号获得{high}票，被放逐出局。", target=out)
            if not self._check_win():
                yield from self._hunter_skill(out)
        elif self.tied or set(leaders) == self.alive:
            self._emit("tie", "平票未决，本轮无人被放逐。")
        else:
            targets = "、".join(f"{s}号" for s in leaders)
            self._emit("tie", f"{targets}并列最高票，其余存活玩家将进行一次加投。")
            self._prepare_vote(leaders)

    def step(self):
        if self.winner or self.pending:
            return
        self.version += 1
        self.phase = self.upcoming
        logger.debug("对局推进 game=%s step=%d phase=%s", self.id, self.version, self.phase)
        actions = {"night": self._night, "hunt": self._hunt, "inspect": self._inspect,
                   "witch": self._witch, "dawn": self._dawn, "speech": self._speech,
                   "vote": self._vote, "runoff": self._vote, "reveal": self._reveal, "tally": self._tally}
        self._turn = actions[self.phase]()
        if self._turn is not None:
            self._resume_turn()

    def _resume_turn(self, move=None):
        # The suspended phase retains its local choices and all already applied effects.
        try:
            self.pending = self._turn.send(move)
        except StopIteration:
            self._turn = self.pending = None

    def submit(self, choice, speech=None, reason=None):
        if not self.pending:
            raise ValueError("当前没有等待确认的行动。")
        if not any(type(choice) is type(o) and choice == o for o in self.pending["options"]):
            raise ValueError("请选择本回合允许的目标或行动。")
        if reason is not None and (not isinstance(reason, str) or len(reason) > 160):
            raise ValueError("私密备注最多 160 字。")
        move = {"choice": choice, "reason": (reason or "").strip()}
        if self.pending["action"] == "speak":
            if not isinstance(speech, str) or not 1 <= len(speech.strip()) <= 400:
                raise ValueError("请输入 1 至 400 字的公开发言。")
            move["text"] = speech.strip()
        self.version += 1
        self._resume_turn(move)

    def snapshot(self, omniscient=False, *, participant=False):
        seat = self.human if participant else None
        omniscient = omniscient and self.human is None
        mode = "player" if seat else "audience" if self.human else "spectator"
        pack = [s for s, role in self.roles.items() if role == "狼人"] if self.roles.get(seat) == "狼人" else []
        players = self._players()
        for player in players:
            if omniscient or self.winner or player["seat"] == seat or player["seat"] in self.revealed or player["seat"] in pack:
                player["role"] = self.roles[player["seat"]]
        events = []
        for i, (audience, event) in enumerate(self.events):
            if audience is None or omniscient or (seat and seat in audience):
                record = dict(event)
                if omniscient or (seat and event["actor"] == seat):
                    record.update(self.notes.get(i, {}))
                events.append(record)
        next_label = NEXT[self.upcoming]
        if self.pending:
            next_label = "确认我的行动" if seat else "等待玩家确认"
        elif self.upcoming == "speech":
            next_label = f"听{self.speakers[0]}号发言"
        elif self.upcoming in ("vote", "runoff"):
            next_label = f"{self.voters[len(self.ballots)]}号封票"
        elif self.upcoming == "reveal":
            next_label = f"公开{self.ballots[self.opened][0]}号的票"
        return {"id": self.id, "seed": self.seed if not self.human else None, "version": self.version, "day": self.day,
                "mode": mode, "mySeat": seat, "pending": self.pending if seat else None,
                "phase": self.phase, "phaseLabel": PHASES[self.phase], "next": next_label,
                "progress": self.progress, "config": self.config,
                "boards": [table_config(n, rule) for n, rule in DEFAULT_RULE.items()], "rules": RULES,
                "winner": self.winner, "players": players, "events": events,
                "engine": self.model.model if self.model and not self.fallback else "本地策略",
                "fallback": self.fallback}
