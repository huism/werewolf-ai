import argparse
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

from .agents import ChatModel
from .game import Game
from .logging_config import LEVELS, configure_logging
from .rules import BOARDS, RULES
from .server import TableServer


logger = logging.getLogger("werewolf.cli")


def project_settings():
    """Read project settings, with the process environment taking priority."""
    keys = ("WEREWOLF_BASE_URL", "WEREWOLF_MODEL", "WEREWOLF_API_KEY", "WEREWOLF_LOG_LEVEL", "WEREWOLF_LOG_FILE")
    settings = {}
    path = Path(__file__).resolve().parent.parent / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.strip().removeprefix("export ").partition("=")
            name = name.strip()
            if sep and name in keys:
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                    value = value[1:-1]
                settings[name] = value
    return {name: os.getenv(name, settings.get(name, "")) for name in keys}


def model_settings():
    settings = project_settings()
    return {name: settings[name] for name in ("WEREWOLF_BASE_URL", "WEREWOLF_MODEL", "WEREWOLF_API_KEY")}


def main():
    parser = argparse.ArgumentParser(description="雾林议会 · 多 AI 狼人杀")
    parser.add_argument("--port", type=int, default=8765, help="本地观战端口，默认 8765")
    parser.add_argument("--seed", type=int, help="固定随机种子，复现本地策略对局")
    parser.add_argument("--simulate", action="store_true", help="直接在终端模拟完整一局")
    parser.add_argument("--players", type=int, choices=BOARDS, default=6, help="桌面人数")
    parser.add_argument("--rule", choices=RULES, help="city 屠城，edge 屠边；默认六人屠城、九人屠边")
    parser.add_argument("--omniscient", action="store_true", help="在终端显示夜间私密行动")
    parser.add_argument("--llm", action="store_true", help="使用环境变量中配置的聊天模型")
    parser.add_argument("--log-level", type=str.upper, choices=LEVELS, help="运行日志级别，默认 INFO")
    parser.add_argument("--log-file", help="额外写入轮转日志文件，默认只输出到终端")
    args = parser.parse_args()
    try:
        settings = project_settings()
        level = args.log_level or settings["WEREWOLF_LOG_LEVEL"].strip().upper() or "INFO"
        filename = args.log_file if args.log_file is not None else settings["WEREWOLF_LOG_FILE"]
        configure_logging(level, filename)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"无法读取项目配置或初始化日志（{type(exc).__name__}），请检查 .env 编码、日志级别、文件路径及权限。\n")
    if not 0 <= args.port <= 65535:
        parser.error("端口范围为 0 到 65535")
    if args.seed is not None and not 0 <= args.seed < 2**32:
        parser.error("种子范围为 0 到 4294967295")
    model = None
    if args.llm:
        base = settings["WEREWOLF_BASE_URL"]
        model_id = settings["WEREWOLF_MODEL"]
        try:
            url = urlsplit(base)
            valid_endpoint = url.scheme in ("http", "https") and url.hostname
        except ValueError:
            valid_endpoint = False
        if not valid_endpoint or not model_id:
            logger.error("模型配置无效，请检查 WEREWOLF_BASE_URL 和 WEREWOLF_MODEL")
            parser.error("--llm 需要设置 WEREWOLF_BASE_URL 和 WEREWOLF_MODEL")
        model = ChatModel(base, model_id, settings["WEREWOLF_API_KEY"])
    if args.simulate:
        game = Game(args.seed, model, args.players, args.rule)
        print(f"雾林议会 · {args.players}人{game.config['name']} · 种子 {game.seed}")
        cursor = 0
        while True:
            state = game.snapshot(args.omniscient)
            for event in state["events"][cursor:]:
                speaker = f"{event['actor']}号 · " if event["kind"] == "speech" else ""
                print(f"[第{event['day']}轮] {speaker}{event['text']}")
                if "reason" in event:
                    target = f"（已选{event['sealedTarget']}号）" if "sealedTarget" in event else ""
                    print(f"  私密依据{target} · {event['reason']}")
            cursor = len(state["events"])
            if game.winner:
                break
            game.step()
        if state["fallback"]:
            print("模型决策失败，本局已回退到本地策略。")
        print("  ".join(f"{p['seat']}号 {p['name']}／{p['role']}" for p in state["players"]))
        return
    try:
        server = TableServer(args.port, args.seed, model, args.players, args.rule)
    except OSError as exc:
        logger.error("服务启动失败 port=%d error=%s errno=%s", args.port, type(exc).__name__, exc.errno)
        parser.exit(1, f"无法启动观战台：{exc}\n可用 --port 指定其他端口。\n")
    with server:
        logger.info("观战台已启动 port=%d", server.server_port)
        print(f"雾林议会  http://127.0.0.1:{server.server_port}  (Ctrl+C 退出)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            logger.info("观战台停止 port=%d", server.server_port)


if __name__ == "__main__":
    main()
