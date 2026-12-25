"""One owner-confirmed password verification on the official chat page only."""
import re
import time

from playwright.sync_api import Error

import verify


class Halt(Exception):
    """Fixed, non-sensitive status only."""


def require(ok, status):
    if not ok:
        raise Halt(status)


def take_secret(env):
    password = env.pop("V4_LOGIN_PASSWORD", "")
    enabled = env.pop("V4_PASSWORD_CHECK", "false")
    require(enabled in ("true", "false"), "invalid_mode")
    if enabled == "false":
        return None
    require(password and "\n" not in password and "\r" not in password, "missing_secret")
    require(env.get("RUNNER_DEBUG") != "1" and not env.get("DEBUG")
            and not env.get("PWDEBUG"), "debug_disabled")
    return password


def guard_page(page):
    require(not page.is_closed() and len(page.context.pages) == 1 and verify.is_chat(page.url),
            "unexpected_password_page")
    require(not page.evaluate(verify.PROBE)["challenge"], "further_verification")
    require(not page.locator('iframe[src*="captcha" i]:visible, iframe[src*="verify" i]:visible, '
                             '[data-slate-editor]:visible, .conversationConversationItemwrapper:visible').count(),
            "unexpected_password_page")


def text_match(labels):
    # Use the visible control's exact text, never its position. If a label
    # contains spans only the innermost matching element can be selected.
    test = " or ".join(f"normalize-space(.)='{v}'" for v in labels)
    return f"xpath=.//*[({test}) and not(.//*[{test}])]"


def exposed(element):
    return element.evaluate("""el => {
        const b=el.getBoundingClientRect();
        const hit=document.elementFromPoint(b.x+b.width/2,b.y+b.height/2);
        return el.isConnected && el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})
            && !el.closest('a[href],iframe,[contenteditable],textarea,[disabled],[aria-disabled=true]')
            && hit && el.contains(hit);
    }""")


def choose_option(page):
    guard_page(page)
    choice = page.locator(text_match(["验证登录密码"])).filter(visible=True)
    require(choice.count() == 1 and exposed(choice), "password_option_unavailable")
    in_panel = choice.evaluate("""el => {
        for(let p=el.parentElement;p && p!==document.body;p=p.parentElement) {
            if(p.querySelector('input[type=tel],input[placeholder*="手机号"],[data-slate-editor]')) break;
            if([...p.querySelectorAll('div,h1,h2,h3,h4,span,p,strong')].some(node =>
                node.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) &&
                /^(身份验证|安全验证|验证身份|请选择验证方式)$/.test(node.innerText.trim()))) return true;
        }
        return false;
    }""")
    require(in_panel, "unconfirmed_password_panel")
    choice.click(timeout=3500)


BUTTONS = ["确定", "确认", "提交", "下一步", "验证", "完成", "立即验证", "确认验证",
           "验证并登录", "确认登录", "提交验证", "确认提交"]


def form_scope(field):
    return field.evaluate_handle("""(el, actions) => {
        if (el.type!=='password' || el.disabled || el.readOnly || el.value ||
            el.autocomplete==='new-password' || el.getRootNode()!==document) return null;
        if (el.form && new URL(el.form.action,location.href).origin!==location.origin) return null;
        for (let p=el.parentElement; p && p!==document.body; p=p.parentElement) {
            if (p.querySelector('[contenteditable],input[type=tel],input[placeholder*="手机号"],'
                +'input[placeholder*="验证码"],input[autocomplete="one-time-code"]')) return null;
            const labels=[...p.querySelectorAll('div,span,p,h1,h2,h3,h4,label,button,strong')]
                .filter(n=>n.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}))
                .map(n=>n.innerText.trim());
            const passwordPrompt = /(?:登录密码|输入密码)/.test(el.placeholder) ||
                labels.some(t=>/^(验证登录密码|请输入登录密码|输入登录密码|验证密码|登录密码)$/.test(t));
            const identity = labels.some(t=>/^(身份验证|验证身份|安全验证|验证登录密码|输入登录密码|请输入登录密码|验证密码)$/.test(t));
            if (identity && passwordPrompt && labels.some(t=>actions.includes(t)) &&
                p.querySelectorAll('input[type=password]').length===1)
                return p;
            if (p.matches('[role=dialog],[aria-modal=true]')) return null;
        }
        return null;
    }""", BUTTONS).as_element()


def find_form(page):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        guard_page(page)
        fields = page.locator('input[type="password"]:visible')
        if fields.count() == 1:
            field = fields.element_handle(timeout=1200)
            if field and exposed(field):
                panel = form_scope(field)
                if panel:
                    return field, panel
        page.wait_for_timeout(300)
    raise Halt("password_form_unavailable")


def matching_controls(field, panel, button):
    return field.evaluate("""(f,[p,el]) => {
        const c = el.closest('button,input[type=submit]');
        return p.isConnected && p.contains(f) && p.contains(el) && f.type==='password' &&
            !f.disabled && !f.readOnly && !el.closest('a[href]') &&
            location.origin==='https://www.douyin.com' && /^\\/chat\\/?$/.test(location.pathname) &&
            !p.querySelector('a[download],input[autocomplete="one-time-code"]') &&
            (!f.form || (new URL(f.form.action,location.href).origin===location.origin &&
                (!f.form.target || f.form.target==='_self'))) &&
            (!c || (!c.hasAttribute('formaction') && !c.hasAttribute('formtarget') &&
                !c.hasAttribute('formmethod') && c.form===f.form &&
                (!c.form || c.type==='button' || c.form.method==='post')));
    }""", [panel, button])


def submit_once(page, password, note):
    """The caller cannot retry on an uncertain result. Never take a screenshot here."""
    try:
        choose_option(page)
        note("password_option_selected")
        field, panel = find_form(page)
        candidates = panel.query_selector_all(text_match(BUTTONS))
        visible = [b for b in candidates if b.is_visible()]
        require(len(visible) == 1, "unknown_submit_control")
        button = visible[0]
        guard_page(page)
        require(exposed(field) and field.evaluate("f => !f.value") and
                matching_controls(field, panel, button), "form_changed")
        field.fill(password, timeout=3000)
        del password
        note("password_filled")
        page.wait_for_timeout(600)
        guard_page(page)
        require(button.is_visible() and button.is_enabled() and exposed(button) and
                matching_controls(field, panel, button) and field.evaluate("f => !!f.value") and
                button.inner_text().strip() in BUTTONS, "form_changed")
        note("password_submit_reserved")
        button.click(timeout=3500)
        note("password_submitted_once")
    except Error:
        raise Halt("password_ui_stopped") from None


def check_outcome(page, observe):
    # Only wait for transition. A remaining challenge, bad password, or timeout
    # terminates the check without reloading the form or submitting again.
    start = time.monotonic()
    while time.monotonic()-start < 32:
        page.wait_for_timeout(500)
        require(len(page.context.pages)==1 and verify.is_chat(page.url), "unexpected_password_page")
        if page.get_by_text(re.compile(r"^(密码错误|密码不正确|登录密码错误|登录密码不正确|账号或密码错误|验证失败|操作频繁|请稍后再试)")).filter(visible=True).count():
            raise Halt("password_rejected_or_limited")
        state = observe(page, "after_password")
        if state == "list_ready":
            return
        if state in ("verification_required","page_error") and time.monotonic()-start > 5:
            raise Halt("further_verification")
    raise Halt("password_result_unconfirmed")
