# 雾林议会

一个用 Python 实现的六人、九人多智能体狼人杀模拟器。裁判负责发牌、校验行动和结算，每位玩家分别根据自己的身份、私人消息和公开讨论做决定。

首次体验可以用内置策略完整打完一局，无需注册账号、下载模型或安装 Python 第三方库。开发资料见[项目资料索引](docs/README.md)，参与开发见[贡献指南](CONTRIBUTING.md)。

## 本地运行

### 启动本地服务器

从 GitHub 克隆本仓库或通过 **Code → Download ZIP** 下载并解压，进入包含 `werewolf` 和 `tests` 的目录。安装 Python 3.10 或更高版本后，在终端执行：

```powershell
python -m werewolf
```

启动后打开 [本地观战台](http://127.0.0.1:8765/)。服务器在当前终端持续运行，按 `Ctrl+C` 停止。

点击「自动推演」观看第一局，或点击「单步推进」逐人观察。若系统使用 `python3`（macOS/Linux）或 `py`（Windows）启动 Python，下文的 `python` 可相应替换。

如果默认端口 `8765` 已被占用，可以用 `--port` 指定其他端口。

```powershell
python -m werewolf --port 8766
```

使用这个命令启动后，打开 [8766 端口的观战台](http://127.0.0.1:8766/)。

### 使用观战台

在「新开一局」里选择人数、胜法和参与方式。「单步推进」每次处理一个行动或一张选票，「自动推演」默认每步停留 3 秒，可调至 1.5 秒或 0.75 秒。模型响应时间另计。席位旁的气泡提示当前行动，点击头像可查看性格和历轮记录。记录栏会跟随最新消息，上翻后保持阅读位置，点击「回到最新」可恢复跟随。一个服务对应一张桌，刷新页面会回到当前对局，重启服务会重新发牌。

## 亲自入座

点击「亲自入座」，再点「入座并发牌」，裁判会随机分配新桌的座位、身份和性格。点「自动推演」开始。当轮到你发言、投票、加投或使用身份技能时，倒计时会暂停。「先看牌桌」可查看记录，点「我的回合」返回尚未提交的选择。发言、投票和技能都由你亲自确认，原本自动推演的牌桌会在确认后续播。

玩家局只显示你的身份和可见消息。例如，狼人能看到队友，预言家能回看自己的查验。公开及上帝视角切换仅在纯 AI 观战局提供。席位由本浏览器的 Cookie 保留，刷新后仍可确认同一回合。没有该席位的浏览器只能旁观公开记录。

## 玩家性格

每次发牌时独立分配性格，同一桌各不相同。合议型会给多人点名更高权重，反击型更关注投过自己的人，票型派优先参考已经公开的选票。性格也影响 AI 的发言习惯、用药意愿和夜间目标选择。上帝视角可查看 AI 为行动给出的简短依据。真人也会拿到性格卡，具体选择由本人决定。

本地策略与大模型共用公开线索的评分逻辑。模型每次都会收到当前席位的性格卡、逐席得分和证据来源；投票与发言时，还会收到按性格评分排在首位的合法候选人。若本席的查验结果或阵营战术支持其他选择，模型可以说明依据并调整目标。

如果只想在终端看一整局，可以指定种子。相同种子会重现同一局本地策略游戏。

```powershell
python -m werewolf --simulate --players 9 --rule edge --seed 42 --omniscient
```

## 接入大模型

默认玩家使用本地策略，根据查验、发言、票型和各自倾向选择行动。加上 `--llm` 后，每次决策都会单独请求一个兼容 Chat Completions 的服务。所有座位可以共用一个模型，传给模型的历史与合法选项按座位隔离。模型返回 `choice` 和一条简短的 `reason`，公开发言另用 `text` 字段。裁判把 `reason` 单独存入观战记录。

首次使用模型时，将 [.env.example](.env.example) 复制为项目根目录的 `.env`，填入服务地址和实际模型名。终端中已设置的同名环境变量优先。以已启动的本机 Ollama 为例，配置如下。服务需要鉴权时再填写 `WEREWOLF_API_KEY`。

```dotenv
WEREWOLF_BASE_URL=http://localhost:11434/v1
WEREWOLF_MODEL=glm-4.7-flash:latest
```

`WEREWOLF_MODEL` 填服务接受的模型名或部署别名，程序将其原样发送。所有模型共用一套请求流程，优先请求简短决策和符合合法选项的 JSON。遇到 HTTP 400 或 422，会先移除可选的 `reasoning_effort`，必要时再移除 `response_format`，用基础 Chat Completions 请求重试。后续行动复用成功的参数组合，裁判始终校验返回的选项和文本。

启动观战台，在牌桌底部可核对当前决策引擎名称。

```powershell
python -m werewolf --llm
```

也可以组合使用 `--llm --simulate`。模型超时、连接失败或返回非法行动时，裁判会为当前决策及本局余下行动启用本地策略，观战台底部会显示回退状态。使用远程服务时，玩家可见的对局上下文会发送到配置的地址。随机种子只控制本地随机过程，大模型回复由服务决定。

## 运行日志

服务端和终端模拟默认以 `INFO` 级别向标准错误输出运行日志。每条记录包含时间、级别、模块和事件，同一局的裁判日志可用 `game=` 后的对局 ID 串起来查看。

| 级别 | 记录内容 |
| --- | --- |
| `DEBUG` | 每步所处的阶段、模型请求耗时、HTTP 访问和多窗口版本冲突 |
| `INFO` | 观战台启停、发牌开局、进入新一夜、终局及获胜阵营 |
| `WARNING` | 模型参数兼容性重试、决策失败并回退本地、被拒绝的 HTTP 请求 |
| `ERROR` | 模型启动配置无效、服务绑定失败、处理请求时发生未预期异常 |

在项目根目录的 `.env` 中可设置日志级别和可选文件。修改后重启进程生效。文件路径相对于启动目录，程序会自动建立父目录，单文件上限 5 MiB，保留 3 份历史文件。

```dotenv
WEREWOLF_LOG_LEVEL=INFO
WEREWOLF_LOG_FILE=logs/werewolf.log
```

临时排查模型问题时，也可以用一条命令启动并覆盖配置：

```powershell
python -m werewolf --llm --log-level DEBUG --log-file logs/werewolf.log
```

优先级为命令行参数、进程环境变量、项目 `.env`、默认值。文件设置留空时仅输出到终端。各级别均省略密钥、Cookie、原始请求与响应、身份牌、封存票向和私密依据。玩家按视角查看对局内容仍使用游戏内的记录栏。

## 本桌规则

- 六人桌为两狼、两民、预言家和女巫，默认屠城。九人桌为三狼、三民、预言家、女巫和猎人，默认屠边。两桌均无警长。新局可更改胜法。[六人配置](https://www.langrensha.net/strategy/2021092802.html) · [九人配置](https://www.langrensha.net/strategy/2021050801.html)
- 狼人互认。本模拟器约定狼队从好人中选袭击对象，最高票目标遭袭，同票时随机选定。每夜固定发出相同数量的指令。
- 预言家每晚查验一名尚未查过的存活玩家，得知其阵营。女巫各有一瓶解药和毒药，一晚最多用一瓶，仅首夜可自救，解药用完后不再得知狼人的袭击目标。夜间行动在黎明同时结算。
- 存活玩家轮流发言，全部封票后逐张公开。最高票者出局，同票时其余存活玩家加投一次，再平票或无人可加投时无人出局。九人桌的猎人被狼袭或放逐出局时，如尚未决出胜负，可亮牌带走一名存活玩家。被毒杀的猎人不能发动技能。终局公布全部身份。
- 好人须淘汰所有狼人。屠城局（`city`）要求狼人淘汰全部好人。屠边局（`edge`）要求狼人淘汰全部村民或全部神职。若同夜双方均达成胜利条件，本桌依狼刀、毒药的先后顺序判胜。[胜负规则](https://langrensha.net/news/20240905-8.html) · [烂柯游艺社法典第 42 条](https://lanke.fun/wp-content/uploads/2023/10/%E7%83%82%E6%9F%AF%E6%B8%B8%E8%89%BA%E7%A4%BE%E7%8B%BC%E4%BA%BA%E6%9D%80%E6%B3%95%E5%85%B8.pdf)

## 验证

在项目根目录执行测试，成功时最后一行显示 `OK`。测试使用本机临时端口和模拟模型服务，无需 API 密钥或运行中的 Ollama。

```powershell
python -m unittest discover -s tests -v
```

规则和信息分发位于 `werewolf/game.py`，本地策略和模型适配位于 `werewolf/agents.py`。浏览器和终端共用同一个裁判实现。

贡献与测试流程见[贡献指南](CONTRIBUTING.md)，安全问题见[报告说明](SECURITY.md)。项目采用 [MIT 许可证](LICENSE)。

<details id="artwork">
<summary>村庄插画的生成信息</summary>

观战桌的[村庄夜景](werewolf/web/village.webp)使用内置 ImageGen 生成，保存为 WebP。生成提示词如下。

> A panoramic night illustration for the scenic background of a Chinese-language Werewolf social deduction tabletop. Richly detailed 1930s woodcut / vintage linocut print of an isolated European medieval hamlet, steep little cottages and a chapel with a thin spire, a handful of warm ochre windows, layers of jagged fir trees on hills in front and at the edges, a large ivory full moon in the upper middle behind thin engraved clouds. Constrained dark palette: anthracite ink, muted pine teal, oxidized sage green, antique ivory, sparse amber. Finely hatched lines, storybook antique illustrated field journal aesthetic, mysterious dramatic moonlight. Panoramic landscape 3:2. Village, moon and rooftops inside the central half, quieter darker framing woods left and right, dark lower margin. Full bleed, no frame, typography, text, letters, panels, icons or people.

</details>
