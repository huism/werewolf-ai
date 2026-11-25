from collections import Counter


BOARDS = {
    6: ["狼人"] * 2 + ["预言家", "女巫"] + ["村民"] * 2,
    9: ["狼人"] * 3 + ["预言家", "女巫", "猎人"] + ["村民"] * 3,
}
DEFAULT_RULE = {6: "city", 9: "edge"}
RULES = {
    "city": {"name": "屠城", "description": "狼人淘汰全部好人获胜。"},
    "edge": {"name": "屠边", "description": "狼人淘汰全部村民或全部神职获胜。"},
}


def table_config(players, rule=None):
    if type(players) is not int or players not in BOARDS:
        raise ValueError("请选择 6 人或 9 人阵容。")
    rule = DEFAULT_RULE[players] if rule is None else rule
    if not isinstance(rule, str) or rule not in RULES:
        raise ValueError("请选择屠城或屠边规则。")
    return {"players": players, "roles": dict(Counter(BOARDS[players])), "rule": rule,
            "name": RULES[rule]["name"], "description": RULES[rule]["description"]}
