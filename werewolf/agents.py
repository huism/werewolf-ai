"""Players receive a seat-specific observation and a finite set of legal choices."""

import json
import logging
import random
from dataclasses import dataclass
from http.client import HTTPException
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)


NAMES = ["渡鸦", "白桦", "余烬", "夜莺", "青苔", "苍石", "银杏", "山雀", "流萤"]


@dataclass(frozen=True)
class Personality:
    name: str
    approach: str
    speech: str
    consensus: float  # Public accusations against a candidate
    claim: float      # Publicly claimed inspection
    ballot: float     # Published votes against a candidate
    defense: float    # A candidate previously voted against this seat
    commitment: float # This seat previously named the candidate
    risk: float       # Willingness to spend potions or act on limited evidence

    def observation(self):
        return {"name": self.name, "approach": self.approach, "speech_example": self.speech,
                "evidence_weights": {"他人点名": self.consensus, "查验声明": self.claim,
                                     "已开票向": self.ballot, "对方曾投我": self.defense,
                                     "自己此前点名": self.commitment}, "risk": self.risk}


PERSONALITIES = (
    Personality("求证型", "优先核对查验声明，孤立的指控权重低。", "关于{n}号，有谁能给出可以核对的依据？", .18, 2.4, .25, .25, .5, .3),
    Personality("合议型", "综合多人点名，愿意和队友形成一致选择。", "我想把大家对{n}号的疑点放在一起听。", 1.5, .7, .45, .2, .35, .55),
    Personality("反击型", "优先追查投过自己的人，面对可疑目标更敢行动。", "我先点{n}号，咱们把理由当面说清楚。", .25, .8, .3, 3.4, .7, .9),
    Personality("票型派", "优先看已经开出的票，口头点名只作辅助。", "我先记下{n}号，看最后的票能不能对上。", .2, .6, 2.2, .7, .45, .45),
    Personality("执着型", "倾向追踪自己曾点过的对象，直到出现更强证据。", "我想把{n}号这条线问到底。", .3, 1.1, .4, .4, 2.5, .65),
    Personality("谨慎型", "重视查验与可核实的票型，缺少证据时保留技能。", "暂时观察{n}号，我想再听一轮。", .22, 1.7, .95, .35, .4, .15),
    Personality("直觉型", "线索相近时坚持初始判断，愿意冒险。", "我直觉上更怀疑{n}号，先听你的回应。", .18, .6, .24, .5, .8, .95),
    Personality("倾听型", "留意其他玩家的质疑，也给查验声明较高权重。", "大家先别跟票，我想听{n}号回应这些问题。", .95, 1.3, .45, .25, .4, .4),
    Personality("独立型", "少受集体点名影响，优先跟进自己的判断和已开票记录。", "我自己重点观察{n}号，请说说你的立场。", .1, .9, .8, .45, 1.4, .7),
)


class LocalAgent:
    def __init__(self, seat, seed, personality):
        self.seat = seat
        self.rng = random.Random(seed)
        self.personality = personality

    def public_evidence(self, view):
        """Sum public clues by candidate using this seat's dealt personality."""
        profile = self.personality
        signals = {p["seat"]: {} for p in view["players"]}

        def weigh(seat, weight, reason):
            signals[seat][reason] = signals[seat].get(reason, 0) + weight

        for event in view["history"]:
            target, actor = event.get("target"), event.get("actor")
            if target is None:
                continue
            if event["kind"] == "speech":
                if actor == self.seat:
                    weigh(target, profile.commitment, "我之前的发言已经点过这个座位")
                else:
                    weigh(target, profile.consensus, "其他玩家在公开发言中点过这个座位")
                    if "查验" in event["text"] and "是狼人" in event["text"]:
                        weigh(target, profile.claim, f"{actor}号公开声称查出了狼人")
            elif event["kind"] == "ballot":
                weigh(target, profile.ballot, "已公开的票型指向这个座位")
                if target == self.seat:
                    weigh(actor, profile.defense, "这个座位曾投过我")
        return signals

    def decide(self, view):
        action, options = view["action"], view["options"]
        profile = self.personality
        wolves = set(view.get("pack", []))
        checks = view.get("checks", {})
        history = view["history"]
        signals = self.public_evidence(view)
        scores = {s: self.rng.uniform(0, .4 + profile.risk) + sum(clues.values()) for s, clues in signals.items()}

        def weigh(seat, weight, reason):
            scores[seat] += weight
            signals[seat][reason] = signals[seat].get(reason, 0) + weight

        for event in history:
            if event["kind"] == "witch_info" and (target := event.get("target")) is not None:
                scores[target] -= 100
        for seat, evil in checks.items():
            weigh(seat, 100 if evil else -100, "我亲自查验过这个座位的阵营")
        for seat in wolves:
            scores[seat] -= 200

        def decision(choice, why, **fields):
            return {"choice": choice, "reason": f"{profile.name} · {why}", **fields}

        def basis(pick):
            positive = {key: weight for key, weight in signals[pick].items() if weight > 0}
            return max(positive, key=positive.get) if positive else "可核实的线索有限，先按初始倾向选择"

        if action == "witch":
            if "save" in options and (view.get("victim") == self.seat or self.rng.random() < .4 + profile.risk * .55):
                return decision("save", f"现在用解药能保住{view['victim']}号和好人的一票。")
            poisons = [o for o in options if o.startswith("poison:")]
            if poisons and view["day"] > 1 and self.rng.random() < profile.risk:
                pick = max(poisons, key=lambda o: scores[int(o.split(":")[1])])
                target = int(pick.split(":")[1])
                return decision(pick, f"{basis(target)}，决定对{target}号用药。")
            return decision("pass", "保留药水，等待更明确的目标。" if len(options) > 1 else "本晚没有合法的用药目标。")

        if action == "inspect":
            pick = max(options, key=scores.get)
            return decision(pick, f"{basis(pick)}，查验尚未验过的{pick}号。")
        if action == "hunt":
            for e in history:
                if e["kind"] == "hunt" and e["day"] == view["day"] and e["target"] in options:
                    weigh(e["target"], profile.consensus * 4, "队友已提议袭击这个座位")
                if e["kind"] == "speech" and e["actor"] in options and "查验" in e["text"]:
                    weigh(e["actor"], profile.claim * 2, "这位玩家曾公开谈到查验")
            pick = max(options, key=scores.get)
            return decision(pick, f"{basis(pick)}，狼队目标选{pick}号。")

        suspects = [s for s in options if s and s not in wolves and checks.get(s) is not False]
        choice = max(suspects or options, key=lambda s: scores.get(s, -300))
        why = f"{basis(choice)}，本次选择{choice}号。"
        if wolves:
            why += "优先把压力放在好人一侧。" if choice not in wolves else "加投候选只剩队友。"
        if action == "shot" and not signals[choice] and self.rng.random() > profile.risk:
            return decision(0, "没有足够证据支持带走一人，选择放弃技能。")
        if action != "speak":
            return decision(choice, why)
        speech = profile.speech.format(n=choice)
        if checks.get(choice):
            speech = f"我是预言家，我查验过{choice}号，是狼人。" + speech
        elif checks and self.rng.random() < .65:
            cleared = next((s for s, evil in checks.items() if not evil), None)
            if cleared:
                speech = f"我查验过{cleared}号，是好人。" + speech
        elif wolves and any(e["kind"] == "speech" and e.get("target") in wolves and "查验" in e["text"] for e in history):
            speech = "报查验也需要票型印证。" + speech
        elif any(e["kind"] == "speech" and e.get("target") == self.seat and e["day"] == view["day"] for e in history):
            speech = "刚才有人点我，我回应一下。" + speech
        return decision(choice, why, text=speech)


class ModelFailure(Exception):
    """A failed model decision can be safely replaced before applying an action."""


class ChatModel:
    def __init__(self, base_url, model, key=None):
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.key = key
        self.optional_fields = ("reasoning_effort", "response_format")

    def _complete(self, payload, response_format):
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        options = {"reasoning_effort": "none", "response_format": response_format}
        fields = self.optional_fields
        while True:
            body = {**payload, **{key: options[key] for key in fields}}
            request = Request(self.url, json.dumps(body).encode(), headers)
            started = monotonic()
            try:
                with urlopen(request, timeout=120) as response:
                    result = json.load(response)
            except HTTPError as exc:
                if not fields or exc.code not in (400, 422):
                    raise
                exc.close()
                logger.warning("模型请求参数被拒，移除可选参数后重试 http_status=%d field=%s", exc.code, fields[0])
                # Keep structured output if possible, then try plain Chat Completions.
                fields = fields[1:]
                continue
            self.optional_fields = fields
            logger.debug("模型请求完成 elapsed_ms=%d", (monotonic() - started) * 1000)
            return result

    def decide(self, view):
        instruction = (
            "你是一位独立的狼人杀玩家。table 给出了本桌阵容和狼方胜利条件，所有狼人出局则好人胜。"
            "persona 是你自己的性格卡。evidence_weights 中权重越高，对应线索越影响你的判断；"
            "risk 越接近1，证据有限时越愿意用药或开枪。结合身份目标决定票向和技能。"
            "public_evidence 按本席性格对公开疑点打分，从高到低排列。persona_priority 是据此算出的"
            "投票或点名首选席号。首选非空时优先从中选择；如有更强的身份信息或战术依据，解释为何偏离。"
            "发言用 speech_example 的语气回应桌上事实。其他人的性格不能作为身份线索。"
            "已知阵营信息优先。先用 reason 写明最影响选择的已知线索；涉及座位时点明据此选择的座位。"
            "最后填写 choice，确保它与 reason、公开发言指向同一选择。"
            "history 是你能听见的记录，其他玩家的发言可能是谎言。只能选择 options 中的值，保持类型。"
            "hunt 为狼队袭击提议，inspect 为查验，witch 为用药，vote 为投票，shot 为猎人技能（0 为放弃）。"
            "speak 时 choice 是你公开怀疑的座位，0 表示不点名，用 text 给出一段简短中文桌上发言。"
            "只输出 JSON，包含 choice 和 reason，发言时另含 text。reason 用一句中文注明本次选择的一条游戏依据或目的，"
            "供上帝视角复盘；无需逐步推理。其他玩家看不到 reason。"
        )
        payload = {"model": self.model, "messages": [
            {"role": "system", "content": instruction},
            {"role": "user", "content": json.dumps(view, ensure_ascii=False)},
        ]}
        options = view["options"]
        properties = {"reason": {"type": "string"}}
        if view["action"] == "speak":
            properties["text"] = {"type": "string"}
        properties["choice"] = {"type": "integer" if type(options[0]) is int else "string", "enum": options}
        schema = {"type": "object", "properties": properties,
                  "required": list(properties), "additionalProperties": False}
        response_format = {"type": "json_schema", "json_schema": {
            "name": "werewolf_move", "strict": True, "schema": schema}}
        try:
            envelope = self._complete(payload, response_format)
            content = envelope["choices"][0]["message"]["content"].strip()
            if content.startswith("```") and content.endswith("```"):
                content = content.partition("\n")[2][:-3].strip()
            result = json.loads(content)
            if not isinstance(result, dict):
                raise ValueError("response must be an object")
            choice = result["choice"]
            if not any(type(choice) is type(item) and choice == item for item in view["options"]):
                raise ValueError("illegal choice")
            if view["action"] == "speak":
                if not isinstance(result.get("text"), str) or not result["text"].strip():
                    raise ValueError("empty speech")
                result["text"] = result["text"].strip()[:400]
            reason = result.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError("missing decision reason")
            result["reason"] = reason.strip()[:160]
            return result
        except HTTPError as exc:
            raise ModelFailure(f"模型服务返回 HTTP {exc.code}") from exc
        except (URLError, OSError, HTTPException, ValueError, KeyError, IndexError, TypeError, AttributeError,
                EOFError) as exc:
            raise ModelFailure("模型连接失败或返回了无效决策") from exc
