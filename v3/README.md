# V3 加密状态验证

从 **Actions → V3 加密状态验证 → Run workflow** 手动运行。仅仓库所有者能从 `main` 触发，默认模式为 `demo-read`。工作流不能发送消息，也没有定时任务。

| 模式 | 读取和写入 |
| --- | --- |
| `demo-read` | 在断网浏览器验证已有演练快照，只读，不注入写入令牌 |
| `demo-init` | 仅当演练文件不存在时创建第 1 版，已初始化时停止 |
| `demo-next` | 读回演练状态，计数加一，通过复核后保存 |
| `demo-expired` | 在内存移除虚构登录标记，检查原 Gist 版本和密文均未变化。不注入写入令牌 |
| `session-init` | 仅在明确选择后使用单独提供的 V2 初始状态，已有真实快照时拒绝覆盖 |
| `session-check` | 恢复指定站点的状态，只读检查登录和置顶，通过后保存更新的状态 |

演练文件为 `v3-demo.enc.json`，真实会话文件为 `v3-session.enc.json`，互不覆盖。演练仅使用 `v3-test.invalid`、虚构 Cookie 和 localStorage。会话模式沿用 V2 的站点范围及名称校验，只持久化限定范围的 Cookie 和校验信息，不保存其他网站、浏览历史或聊天正文。名称一致不能证明账号身份。

## 配置

在 **Settings → Environments → v3-state-test** 为 `main` 分支配置单独的环境 Secrets。请勿把密钥、令牌、登录内容或完整 Gist 链接写进代码、日志或工作流输入。

| Secret | 用途 |
| --- | --- |
| `V3_GIST_ID` | 所有者账号下 Secret Gist 的 ID |
| `V3_KEY` | 随机 32 字节密钥的 Base64 表示。密钥丢失后无法解密旧快照 |
| `V3_GIST_TOKEN` | 写入所需的短期细粒度令牌，仅授权账户权限 Gists 读写。该权限覆盖账号下的 Gist，不能限制到单个 Gist |
| `V3_INITIAL_STATE` | 可选，仅供 `session-init` 使用的 V2 格式初始状态。初始化成功后移除。V3 不会自动读取 V2 环境中的 Secret |

在新环境初始化时可用本机 `v3/setup_demo.py`，它通过已授权的 GitHub CLI 检查环境保护，读取 `V3_GIST_ID` 和可选的 CLI 路径 `V3_GH`，生成并写入密钥和 ID，随后运行两次更新和一次失效演练。若已配置，它会拒绝重置。已有数据时请不要重新生成密钥。

## 结果与故障处理

- `read_verified` 表示云端可解密并读回演练数据。`verified` 与 `session_verified` 表示新版本已写入并回读核对。`expired_unchanged` 表示模拟失效后原版本和密文都未变。
- 候选状态必须在全新的浏览器上下文中再次通过校验。登录失效、额外验证、置顶变化、解密失败、文件截断或版本冲突时不提交新数据。旧快照无法恢复服务端已撤销的会话。
- 使用 AES-256-GCM，每次加密使用新的 12 字节随机 nonce，并绑定仓库、Gist 和文件名。Gist 保留历史版本，知晓链接的人可以看到密文。密钥或会话泄露时，请先撤销相关授权。
- 同一仓库内的运行会排队。写回前再次核对版本，但 Gist 的 PATCH 没有原子版本条件。请保持单一写入方，避免同时手动编辑。网络中断时不会盲目重试，若结果为 `write_unconfirmed`，先核对远端版本。

本机回归测试需要 Windows、Python 3.12 及项目 Chromium。在根目录执行以下命令。

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $PWD 'v2\browser'
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r v3/requirements.txt
.\.venv\Scripts\python.exe -m playwright install --no-shell chromium
.\.venv\Scripts\python.exe -B -X utf8 v3/test_store.py
```
