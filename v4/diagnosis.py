"""Fixed UI observations only. Never record names, free text, URLs or inputs."""
from urllib.parse import urlsplit

import verify
from send import PIN, ROW


SIGNALS = r"""({row, pin}) => {
    const visible = e => {
        const b = e.getBoundingClientRect();
        const s = getComputedStyle(e);
        return b.width > 1 && b.height > 1 && b.top < innerHeight && b.bottom > 0 &&
               b.left < innerWidth && b.right > 0 && s.visibility === 'visible' &&
               s.display !== 'none' && s.opacity !== '0';
    };
    const shown = s => [...document.querySelectorAll(s)].filter(visible);
    const rows = shown(row);
    const labels = [...document.querySelectorAll('div,span,p,h1,h2,h3,h4,button,label')]
        .filter(e => !e.childElementCount && !e.closest(
            '[class*="conversation" i],[class*="message" i],[contenteditable]') && visible(e));
    const has = pattern => labels.some(e => pattern.test(e.textContent.trim()));
    const prompt = has(/^(登录后免费畅享高清视频|扫码登录|密码登录|验证码登录|登录抖音)$/) ||
        shown('input[placeholder*="手机号"],input[type=password],[class*="login-modal" i]').length > 0;
    const security = has(/^(安全验证|身份验证|验证身份|请选择验证方式|请完成安全验证|请完成以下验证|人脸验证|验证手机号|请验证身份|请确认是你本人操作|请使用抖音扫码验证|请进行身份验证)$/) ||
        shown('iframe[src*="captcha" i],iframe[src*="verify" i],[id*="captcha" i]').length > 0;
    return {
        login: prompt,
        verification: security,
        pending: has(/^(扫码成功|请在手机上确认登录|请在手机上确认|请在抖音上确认登录|扫码成功，请在手机上确认登录|等待手机确认)$/),
        expired: has(/^(二维码已失效|二维码失效|二维码已过期|二维码已失效，点击刷新|扫码已过期|请刷新二维码)$/),
        error: has(/^(登录失败|登录异常|网络异常|网络错误|加载失败|当前网络不佳|请稍后再试|操作频繁|系统繁忙|访问受限)$/),
        rows: Math.min(2, rows.length),
        pins: Math.min(2, rows.filter(e=>e.classList.contains(pin)).length),
        top: rows.length > 0 && rows[0].parentElement.dataset.index === '0',
        first: rows.length > 0 && rows[0].classList.contains(pin)
    };
}"""


def official(url):
    target = urlsplit(url)
    return target.scheme == "https" and target.netloc in ("www.douyin.com", "douyin.com")


def observe(page):
    if not official(page.url):
        raise ValueError("wrong_site")
    flags = page.evaluate(verify.PROBE)
    data = page.evaluate(SIGNALS, {"row": ROW, "pin": PIN})
    data["verification"] |= flags["challenge"]
    data["search"] = flags["search"]
    data["chat"] = verify.is_chat(page.url)
    data["old"] = verify.classify(data["chat"], flags)
    return data


def status(d):
    if d["verification"]:
        return "verification_required"
    if d["error"]:
        return "page_error"
    if d["expired"]:
        return "qr_expired"
    if d["pending"]:
        return "phone_confirmation_pending"
    if d["login"]:
        return "login_panel"
    if not d["chat"]:
        return "outside_chat"
    if d["rows"]:
        return "list_ready"
    if d["search"]:
        return "search_without_rows"
    return "no_list_detected"


def summary(stage, d):
    # Counts are capped at two. No other page-derived values reach the logger.
    fields = ("login", "verification", "chat", "search", "rows", "pins", "top", "first")
    values = ",".join(f"{key}={int(d[key])}" for key in fields)
    return f"{stage},{status(d)},old={d['old']},{values}"
