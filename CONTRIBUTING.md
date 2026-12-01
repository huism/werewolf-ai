# 参与雾林议会

## 建立开发环境

从 GitHub 克隆自己的 fork，或下载源码后在项目根目录打开终端。使用 Python 3.10 或更高版本。应用、测试和本地模型策略只依赖标准库，浏览器直接加载仓库中的 HTML、CSS 和 JavaScript。

```sh
python -m unittest discover -s tests -v
python -m werewolf --simulate --players 6 --rule city --seed 42
python -m werewolf
```

第一条命令运行回归测试，预期以 `OK` 结束；第二条命令用固定种子打完一局并打印胜方；第三条命令启动浏览器观战台。完整操作步骤见[本地运行](README.md#本地运行)。

## 找到需要修改的代码

| 要修改的内容 | 实现入口 | 验证入口 |
| --- | --- | --- |
| 板型、胜负、技能与视角 | [板型](werewolf/rules.py)、[裁判](werewolf/game.py) | [裁判测试](tests/test_game.py) |
| 性格、模型协议与回退 | [智能体](werewolf/agents.py) | [决策测试](tests/test_game.py)、[HTTP 集成测试](tests/test_server.py) |
| 真人席位、牌桌和操作控件 | [服务](werewolf/server.py)、[前端](werewolf/web/) | [服务测试](tests/test_server.py)、[浏览器验收步骤](docs/测试方案.md) |
| 日志配置与信息过滤 | [日志配置](werewolf/logging_config.py) | [日志测试](tests/test_logging.py) |

## 提交改动

1. 为一个问题开一个分支。修复规则或视角问题时，记录人数、胜法、视角、操作步骤与预期结果。纯本地策略可附一个用于复现的观战种子。
2. 行为变更同步更新相应文档。回归用例优先放在相关测试文件中；涉及模型协议时可使用现有的模拟 HTTP 服务，CI 可以离线于模型运行。
3. 提交前运行全套测试。改动前端脚本时运行 `node --check werewolf/web/app.js`，再按测试方案验证受影响的桌面操作。Node.js 用于脚本检查，运行游戏只需 Python。
4. 用 `git diff --cached` 检查将要公开的改动；环境配置只提交 [.env.example](.env.example)。在 PR 中说明改动原因、验证方式和结果。涉及安全问题时请按照[安全报告说明](SECURITY.md)私下联系。

GitHub Actions 在 push 和 pull request 时运行兼容性测试及历史密钥扫描。具体 Python 版本、平台和命令由 [CI 工作流](.github/workflows/ci.yml) 定义。贡献使用仓库的 [MIT 许可证](LICENSE)。
