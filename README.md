# V2 GitHub Actions 验证

[V3 加密状态验证](v3/README.md)使用独立的环境和工作流。原有 V2 的测试方式不变。

## 只读登录与置顶核对

仓库所有者可从 `main` 手动启动 **V2 只读登录与置顶核对**。仅该作业的最后一个步骤引用 `v2-session-check` 环境的 `V2_STATE`。不要把真实状态放到仓库、示例文件、缓存、工作流输入或日志中。更新工作流或变更仓库写权限前，请检查环境访问策略。

该检查在新的 Chromium 上下文中打开官方聊天页。它只读会话列表，两次核对唯一置顶名称，并与本机基准比较。不点击会话、输入或发送消息。每次独立运行均使用同一快照，不将新状态写回。连续两次通过只能说明该快照在测试时可复用。昵称不能唯一标识账号，也不能独立证明这是私聊。

| 日志中的 V2_RESULT | 含义 |
| --- | --- |
| `login_and_pin_match` | 会话列表稳定，唯一置顶名称匹配 |
| `login_required` 或 `verification_required` | 出现登录或额外验证提示，已停止 |
| `no_pin`、`changed`、`pin_mismatch` | 无置顶、名称中途变化或与基准不符 |
| `not_unique_or_not_ready`、`page_unconfirmed` | 无法可靠识别列表或唯一置顶 |
| `missing_secret` | 未取得测试状态，未打开页面 |

测试状态可能授予账号访问权限。结束使用后，仓库管理员可在 **Settings → Environments → v2-session-check** 删除 `V2_STATE`，并在抖音官方设备管理中检查或撤销不再使用的会话。

## 登录页与运行环境检查

在 **Actions → V2 登录页与运行环境检查** 中查看作业日志。该工作流支持手动运行，向 `main` 推送对 `v2/probe_login.py` 或该工作流文件的修改时也会运行。它分别检查三件事。

1. 在固定路径的离线浏览器目录中查找并写入虚构标记，重启后读回。对比两次工作流开始时的结果，可以判断运行器是否沿用了该目录。
2. 在另一个断网环境里，检查虚构域名 `v2-test.invalid` 下的深色主题和紧凑视图能否随测试文件迁移。程序只接受这两个固定值。请勿用任何账号的真实状态替换示例文件。
3. 单独启动全新的浏览器，访问抖音官方聊天页。遇到唯一且位于表单外的登录按钮时可展开登录面板一次，出现安全验证便停止。日志只报告界面信号，不保存页面截图、二维码或账号数据。

此工作流通过只表示检测到了登录入口。它不验证已登录身份、真实会话迁移、好友或消息。下方是独立的离线回归测试。

## 离线验证

GitHub Actions 在 Windows 上运行 Chromium，用虚构联系人核对置顶识别和系统鼠标键盘操作。测试不需要账号、扫码或 GitHub Secrets。请勿把个人浏览器目录、登录凭据或截图提交到仓库。

## 在 GitHub 上运行

工作流文件位于 `.github/workflows/v2-offline.yml`。首次推送到 `main` 或在该分支修改工作流文件时自动运行。需要复测时，在默认分支上打开 **Actions → V2 离线验证 → Run workflow**。没有每日定时任务。

点击运行记录，在 **Summary** 查看各步骤的结果。若显示 `failure`，展开对应步骤的日志。若显示 `skipped`，该步骤未执行。

| 步骤 | 检查内容 |
| --- | --- |
| 浏览器重启 | 在同一台临时虚拟机上关闭、重开 Chromium，检查模拟数据和页面状态 |
| 置顶识别 | 唯一置顶时核对名称和标题，缺少置顶、置顶过多或中途变更时停止 |
| 浏览器内部输入 | 在断网的模拟聊天页上选中「松果同学」，输入中文和表情，核对收件人、原文和提交次数 |
| Windows 桌面 | 通过 Win32 鼠标和键盘独立完成相同测试，检查运行器是否提供可用的前台窗口 |

若只有桌面步骤失败，先看前台焦点、可用屏幕尺寸和鼠标命中检查。测试保留窗口保护，遇到焦点丢失会直接失败。结果不能证明真实账号跨作业保持登录、私信送达或火花变化。

## 在本地复测

在 Windows 上安装 Python 3.12，并在项目根目录用 PowerShell 运行以下命令。安装依赖需要网络，测试页面使用临时浏览器目录。

```powershell
python -m venv .venv
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $PWD 'v2\browser'
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install --no-shell chromium
.\.venv\Scripts\python.exe -X utf8 v2/test_offline.py -v
.\.venv\Scripts\python.exe -X utf8 v2/test_pinned.py
.\.venv\Scripts\python.exe -X utf8 v2/test_desktop.py --browser
```

下面这项会移动系统鼠标并使用键盘。请保持桌面解锁，不要切换前台窗口。

```powershell
.\.venv\Scripts\python.exe -X utf8 v2/test_desktop.py --desktop
```
