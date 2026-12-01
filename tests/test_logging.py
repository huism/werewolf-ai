import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


class LoggingTests(unittest.TestCase):
    def test_cli_log_levels_rotation_and_separate_game_output(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "logs" / "game.log"
            env = {**os.environ, "PYTHONIOENCODING": "utf-8", "WEREWOLF_LOG_LEVEL": "WARNING",
                   "WEREWOLF_LOG_FILE": str(path)}
            command = [sys.executable, "-m", "werewolf", "--simulate", "--seed", "42", "--omniscient"]
            quiet = subprocess.run(command, capture_output=True, env=env, encoding="utf-8", check=True)
            self.assertEqual(quiet.stderr, "")
            self.assertEqual(path.read_bytes(), b"")
            self.assertIn("私密依据", quiet.stdout)

            with path.open("ab") as stream:
                stream.truncate(5 * 1024 * 1024)
            detailed = subprocess.run([*command, "--log-level", "debug"], capture_output=True,
                                      env=env, encoding="utf-8", check=True)
            logs = path.read_text(encoding="utf-8")
            self.assertEqual(logs, detailed.stderr)
            self.assertTrue(path.with_suffix(".log.1").is_file())
            self.assertIn("INFO werewolf.game 对局开始", logs)
            self.assertIn("DEBUG werewolf.game 对局推进", logs)
            self.assertIn("对局结束", logs)
            self.assertNotIn("私密依据", logs)
            self.assertNotIn("种子", logs)

