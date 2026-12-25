# V2 离线验证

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
