# 安全与隐私

## 报告安全问题

涉及密钥泄露、越权查看私讯、代替玩家操作等问题，请在 GitHub 仓库的 **Security → Report a vulnerability** 中提交私密报告。该入口由维护者在仓库设置中开启。如果按钮尚未出现，可在普通 issue 中仅请求维护者开启私密报告渠道，待渠道建立后再发送细节。[GitHub 私密报告说明](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)

请注明受影响的版本或提交、对局模式、预期的权限边界和实际结果。使用虚构的牌局和测试凭据复现；提交日志或截图前，移除 API 密钥、Cookie、私人地址与正在进行的对局私讯。

## 本地配置与发布检查

- 服务绑定本机回环地址。启用 `--llm` 会向配置的兼容服务发送行动席位能看到的牌局上下文。使用远程模型前请确认服务地址和该席位可发送的数据。
- 项目根目录的 `.env` 仅用于本地配置，公开示例见 [.env.example](.env.example)。运行日志和 Python 缓存也属于本地产物。
- 发布前可在根目录运行下方命令。第一条预期无输出，后两条使用 Gitleaks 8 扫描工作目录和全部引用可达的提交。`--redact=100` 在发现匹配时隐藏匹配值。

```sh
git ls-files -- .env
gitleaks dir --redact=100 .
gitleaks git --redact=100 --log-opts="--all --full-history" .
```

如果真实密钥已经进入 Git，先在签发服务撤销或轮换它，再清理历史并重新扫描。Git 作者和提交者邮箱也随提交公开，发布前请在仓库中配置自己愿意公开的身份或 GitHub 提供的 noreply 邮箱。
