"""Take one in-memory diagnostic screenshot of the owner's current Chromium tab."""
import secrets


_CAPTIONS = (
    "登录", "扫码登录", "扫码成功", "已扫码", "请在手机上确认登录", "登录成功",
    "额外安全验证", "安全验证", "请完成安全验证", "网络异常", "网络错误",
    "二维码已失效", "二维码已过期", "刷新", "重新登录", "重试", "消息", "私信",
    "验证身份", "身份验证", "请完成以下验证", "人脸验证", "请在手机上确认",
    "登录失败", "请稍后再试", "验证码登录", "密码登录", "登录后免费畅享高清视频",
    "请选择验证方式", "操作频繁", "访问受限", "加载失败", "系统繁忙", "请验证身份",
)

# Preserve Chromium's actual boxes, background colours and borders. Only ordinary
# HTML containers can paint. Neither page text nor attribute values leave the DOM.
_PREPARE = r"""
([key, captions]) => {
    const root = document.documentElement;
    if (!document.body || innerWidth !== 960 || innerHeight !== 660 ||
        document.fullscreenElement || document.querySelector(':modal, :popover-open'))
        throw Error('unexpected viewport or top layer');
    const boxes = document.querySelectorAll(
        'html,body,div,main,aside,header,footer,nav,article,section,span,p,' +
        'h1,h2,h3,h4,h5,h6,ul,ol,li,a,b,strong,em,label,button,form,small');
    const sheet = new CSSStyleSheet();
    const probes = new Map();
    const marked = [];
    function cleanup() {
        for (const probe of probes.values()) probe.remove();
        for (const el of marked) {
            el.removeAttribute(key);
            el.removeAttribute(`${key}-hide`);
        }
        document.adoptedStyleSheets = document.adoptedStyleSheets.filter(s => s !== sheet);
    }
    try {
        // A named child has no layout inside an open or closed shadow host,
        // even when the host projects its default slot. Batch the layout checks.
        for (const el of boxes) {
            if (!el.matches('body,div,main,aside,header,footer,nav,article,section,span,p,h1,h2,h3,h4,h5,h6'))
                continue;
            const probe = document.createElement('span');
            probe.slot = key;
            probe.style.cssText = 'all:initial!important;position:fixed!important;visibility:hidden!important';
            probes.set(el, probe);
            el.append(probe);
        }
        const hosts = new Set();
        for (const [el, probe] of probes)
            if (el.shadowRoot || !probe.getClientRects().length) hosts.add(el);
        for (const probe of probes.values()) probe.remove();
        probes.clear();
        for (const el of boxes) {
            if (hosts.has(el) || el.isContentEditable || el.namespaceURI !== root.namespaceURI)
                continue;
            el.setAttribute(key, '');
            marked.push(el);
        }

        // XPath tests exact, single-node captions in the document. Render only
        // our own literals, never a value read from a matching node.
        const strong = `:not(#${key}):not(#${key}):not(#${key})`;
        const rules = [];
        for (const [index, caption] of captions.entries()) {
            const matches = document.evaluate(
                `//*[not(*) and count(text())=1 and normalize-space(.)='${caption}']`,
                document, null, XPathResult.ORDERED_NODE_SNAPSHOT_TYPE, null);
            for (let i = 0; i < matches.snapshotLength; ++i) {
                const el = matches.snapshotItem(i);
                if (el.hasAttribute(key) && el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true}))
                    el.setAttribute(key, String(index));
            }
            const selector = `${strong}[${key}="${index}"]`;
            rules.push(`${selector}::after {
                all:initial!important; content:"${caption}"!important; position:absolute!important;
                inset:0!important; display:flex!important; align-items:center!important;
                justify-content:center!important; white-space:nowrap!important;
                font:14px system-ui!important; color:#162235!important;
                -webkit-text-fill-color:#162235!important; background:#edf2f7!important;
            }`);
        }
        const blank = `
            color:transparent!important; -webkit-text-fill-color:transparent!important;
            -webkit-text-stroke:0 transparent!important; text-shadow:none!important;
            text-decoration:none!important; text-emphasis:none!important; caret-color:transparent!important;
            background-image:none!important; border-image:none!important; list-style:none!important;
            mask:none!important; clip-path:none!important; filter:none!important;
            backdrop-filter:none!important; box-shadow:none!important; shape-outside:none!important;
            transition:none!important; animation:none!important;`;
        sheet.replaceSync(`
            ${strong}, ${strong}::first-line, ${strong}::first-letter { ${blank} }
            ${strong} {content:normal!important}
            ${strong}:not([${key}]) {opacity:0!important; visibility:hidden!important; content-visibility:hidden!important}
            ${strong}::before, ${strong}::after, ${strong}::marker, ${strong}::backdrop, ${strong}::-webkit-scrollbar {
                content:none!important; display:none!important; background:none!important;
            }
            *::selection, *::target-text {color:transparent!important; background:transparent!important}
            [${key}]:not([${key}=""]):where(:not(:root)) {position:relative!important}
            ${rules.join('\n')}`);
        document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
        // A display:contents box does not establish opacity for descendants.
        const unsafe = [...document.querySelectorAll(`*:not([${key}])`)].filter(el =>
            getComputedStyle(el).display === "contents");
        for (const el of unsafe) {
            el.setAttribute(`${key}-hide`, "");
            marked.push(el);
        }
        sheet.insertRule(`${strong}[${key}-hide] {display:none!important}`);
        const valid = () => {
            if (document.documentElement !== root || !document.adoptedStyleSheets.includes(sheet))
                return false;
            for (const el of document.querySelectorAll('*')) {
                const s = getComputedStyle(el);
                if (s.display === 'none') continue;
                if (!el.hasAttribute(key)) {
                    if (s.opacity !== '0' || s.display === 'contents') return false;
                    continue;
                }
                if (s.webkitTextFillColor !== 'rgba(0, 0, 0, 0)' || s.textShadow !== 'none' ||
                    s.backgroundImage !== 'none' || s.borderImageSource !== 'none' ||
                    s.maskImage !== 'none' || s.content !== 'normal' ||
                    getComputedStyle(el, '::before').content !== 'none' ||
                    (!el.getAttribute(key) && getComputedStyle(el, '::after').content !== 'none'))
                    return false;
            }
            return true;
        };
        if (!valid()) throw Error('incomplete redaction');
        return {valid, cleanup};
    } catch (error) {
        cleanup();
        throw error;
    }
}
"""


def capture(page) -> bytes:
    """Return a CSS-pixel PNG, or fail closed without retrying unmasked."""
    session = page.context.new_cdp_session(page)
    key = "data-redact-" + secrets.token_hex(12)
    try:
        session.send("Emulation.setScriptExecutionDisabled", {"value": True})
        try:
            mask = page.evaluate_handle(_PREPARE, [key, _CAPTIONS])
            try:
                png = page.screenshot(type="png", scale="css", caret="initial", timeout=6500,
                                      style=f"html:not([{key}]) {{opacity:0!important}}")
                if not mask.evaluate("m => m.valid()"):
                    raise RuntimeError("redaction changed")
                return png
            finally:
                mask.evaluate("m => m.cleanup()")
                mask.dispose()
        finally:
            session.send("Emulation.setScriptExecutionDisabled", {"value": False})
    finally:
        session.detach()
