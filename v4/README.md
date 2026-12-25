# 在同一台 GitHub 运行器上验证 Chromium 重启

本机双击 `start.cmd`，等候窗口显示。每次启动都会触发一个新作业，先准备好手机。窗口会在约 105 秒后关闭，二维码有效期由抖音决定。请核对窗口标题里的运行编号和手机上的设备登录提示，仅确认自己刚发起的登录。

手机确认后，点击本机窗口里的 **手机已确认，查看诊断画面**。本机会删除本次已下载的登录密文，运行器检测到删除后开始诊断。该信号只表示用户操作完成。网站是否登录成功由页面独立判断。如果页面先出现稳定的会话列表或额外验证，运行器也会自动诊断。没有确认信号或页面变化时，约 200 秒后会记录当时的状态。

两张图分别加密，私钥只在本机进程内。登录画面只在内存中显示，诊断图在云端截图前遮挡隐私内容，本机保存到项目下的 `.local/v4-diagnostic-运行编号.png`。GitHub 只接收密文，保留期设为 1 天。请勿把登录截图、二维码或密码发给他人。

身份验证弹窗中的可见选项按行识别。只保留由允许的界面词语组成的方式名称，屏蔽号码、地址、输入值、二维码和聊天内容。遇到未知文案或未加载的选项，相关位置可能为空。默认只读模式遇到身份验证会停止。

## 可选的单次密码验证

仅适用于仓库所有者从受信任的 `main` 手动启动。在 GitHub 环境 `v4-verification` 中临时设置 `V4_LOGIN_PASSWORD`，限制部署分支为 `main`。可在本机使用下面的命令，按提示隐式输入密码。不要把密码写到命令行、代码或工作流参数里。

```powershell
gh secret set V4_LOGIN_PASSWORD --repo Su-Drachen/douyin_auto --env v4-verification
.\v4\start.cmd --verify-password
```

扫码，在手机核实设备并确认登录后，点本机的 **手机已确认，允许本次密码验证**。此模式等待确认，只有运行器先看到登录密文、随后连续两次确认该文件已删除，才会继续。请勿在运行中手动删除该文件。关窗或超时不会主动发出确认。

诊断截图在填写密码之前完成。若直接出现会话列表则跳过密码。若抖音官方聊天页出现身份验证，只选择唯一的“验证登录密码”，只在匹配的密码框填写并提交一次。出现其他挑战、控件不明确、提交被拒或结果不明时停止。此模式不重新加载表单，重启后不再验证密码。工作流本身没有删除 Secret 的权限，测试结束后可用下面的命令清理。

```powershell
gh secret delete V4_LOGIN_PASSWORD --repo Su-Drachen/douyin_auto --env v4-verification
```

## 重启检查

登录后，程序检查实际渲染的会话行，在顶部核对唯一置顶。仅在默认只读模式下，若初次登录框或空白页停留超过 14 秒，截图后会重新访问官方聊天页一次。第一次浏览器进程完全退出后，用同一个临时配置重开，再比对置顶名称。结束时清理配置。不会点击聊天、发送消息或导出会话，也不使用 Gist、企业微信和旧登录数据。

在 [Actions](https://github.com/Su-Drachen/douyin_auto/actions/workflows/v4-display.yml) 查看对应编号的结果。

| 标记 | 含义 |
|---|---|
| `restart_pin_match` | 新进程无需再次登录，唯一置顶显示名称与之前一致 |
| `owner_confirmation_missing` | 没有收到本人确认，未填写密码 |
| `password_not_needed` | 已看到会话列表，跳过密码 |
| `password_submitted_once` | 已点击一次提交，仍需等待会话列表确认登录 |
| `password_rejected_or_limited`、`further_verification` | 页面提示密码错误、操作受限或需其他验证，已停止 |
| `unconfirmed_*` | 等待时间内没有确认信号，也未观察到稳定的会话列表 |
| `*_verification_required` | 出现额外验证，停止测试 |
| `*_login_panel`、`*_qr_expired` | 仍显示登录框或二维码已失效 |
| `*_search_without_rows`、`*_no_list_detected` | 搜索框可见但没有会话行，或未加载列表 |
| `login_required_after_restart` | 第一次确认登录成功，重启后需要重新登录 |
| `*_no_pin`、`*_not_unique_or_not_ready`、`pin_changed` | 无法稳定确认同一个唯一置顶 |

`V4_UI` 行记录观察阶段、页面状态及固定标志。初次检查为 `initial`，截图时为 `snapshot`，刷新后为 `recheck`，重启后为 `restart`。`old` 仅用于对比旧版判断。`rows` 和 `pins` 取 0、1、2，其中 2 表示至少两条。其余标记 1 表示是，0 表示否。置顶判断只适用于网页已加载的会话，名称匹配不能证明账号身份。

本机启动器只接受已经检查的 main 提交。若仓库升级，请重新审查新版本再更新启动器内的提交号。单次作业的结果不代表不同运行器的 IP、地区或登录保持情况，也不验证私信送达。

## 从 Gist 在另一台运行器检查

此模式单独启用，使用 V3 已有的 `v3-state-test` 环境。请先确认此环境限制为 `main`，且已配置 `V3_GIST_ID`、`V3_GIST_TOKEN` 和 `V3_KEY`。密码验证可选。如果需要，在本机通过 GitHub CLI 临时输入密码，扫码前确认操作属于自己的 GitHub 账号和抖音账号。

```powershell
gh secret set V4_LOGIN_PASSWORD --repo Su-Drachen/douyin_auto --env v3-state-test
.\v4\start.cmd --save-profile --verify-password
```

仅扫码时可直接运行 `.\v4\start.cmd --save-profile`。手机确认后点电脑上的 **手机已确认，允许验证并加密保存**。初次登录和同机重启均通过唯一置顶检查后，V4 使用 V3 的 AES-256-GCM 密钥加密本次专用站点配置，并在原 Gist 新建 `v4-运行编号.enc.json`。文件已存在、版本冲突或状态无法确认时会停止。写入步骤独立于浏览器步骤。看到 `gist_saved_and_verified` 才表示写入和回读校验成功。

配置包括视口、缩放参数、语言、主站 Cookie 和限定名称的站点 localStorage 项。仅保存用于比对的置顶名称和机器名称校验值。不会打包 Windows 用户目录、密码管理器、浏览历史、缓存、IndexedDB 或其他站点配置。登录状态本身仍属敏感数据。[Secret Gist](https://docs.github.com/en/get-started/writing-on-github/editing-and-sharing-content-with-gists/creating-gists) 的链接持有者可读取密文，Gist 有版本历史。请将密钥仅保存在受保护的环境中。

首次作业成功后，移除本次临时密码（如有），再运行独立的只读检查。

```powershell
gh secret delete V4_LOGIN_PASSWORD --repo Su-Drachen/douyin_auto --env v3-state-test
$sourceRun = Read-Host "首次成功保存配置的运行编号"
gh workflow run v4-restore.yml --repo Su-Drachen/douyin_auto --ref main --raw-field "source_run=$sourceRun"
```

恢复时会核对写入作业的提交版本、运行编号和 GitHub 提供的运行器编号。只接受当前版本或已核对的兼容写入版本 `a5960ab`，密文内的版本必须与实际写入作业一致。Windows 机器名称可能复用，因此以不同的 GitHub 运行器编号为准。检查在空的浏览器配置中导入已验证的站点状态，不注入密码或 Gist 写令牌，不会触发登录、截图、点击会话或回写 Gist。

| 运行标记 | 含义 |
|---|---|
| `gist_decrypted_different_runner` | 已核对新机器和来源，解密成功 |
| `profile_loaded` | 浏览器已导入状态，仍需确认网页是否接受 |
| `login_required_after_restore`、`restore_verification_required` | 出现登录或身份验证要求，停止 |
| `restore_pin_changed` | 已识别唯一置顶，但显示名称有变化 |
| `restored_pin_match` | 更换运行器后会话列表可用，唯一置顶显示名称一致 |
