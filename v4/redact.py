"""Take one in-memory diagnostic screenshot of the owner's current Chromium tab."""
import secrets


_CAPTIONS = (
    "登录", "扫码登录", "扫码成功", "已扫码", "请在手机上确认登录", "登录成功",
    "额外安全验证", "安全验证", "请完成安全验证", "网络异常", "网络错误",
    "二维码已失效", "二维码已过期", "刷新", "重新登录", "重试", "消息", "私信",
    "验证身份", "身份验证", "请完成以下验证", "请在手机上确认",
    "登录失败", "请稍后再试", "验证码登录", "密码登录", "登录后免费畅享高清视频",
    "请选择验证方式", "操作频繁", "访问受限", "加载失败", "系统繁忙", "请验证身份",
)

# A label must consist entirely of known UI words. Only matched literals from this
# list can be painted. Digits, punctuation, identifiers and descriptions stay hidden.
_WORDS = """
使用 通过 用 请 从 进行 来 在 向 去 或 方式 的 与 和 其他 其它 推荐 选择
验证 认证 识别 校验 确认 授权 登录 登陆 安全 身份 本人 本机 绑定 已绑定 已登录
手机 号码 手机号 短信 验证码 动态码 语音 电话 来电 接听 接收 发送 获取 移动
人脸 刷脸 扫脸 活体 实人 实名 信息 身份证 证件 个人 资料 拍摄
扫 扫码 扫描 扫一扫 二维码 抖音 抖音号 客户端 端 APP App app 应用
设备 常用 原 可信 受信任 新 旧 其他设备 已有 授信 任一
密码 登录密码 支付密码 账号 帐号 账户 邮箱 邮件 好友 辅助 帮助
第三方 微信 QQ 微博 支付宝 银行卡 卡号 人工 申诉 找回 自助 反馈 以上 都无法使用
无法 验证方式 更换 更多 其他方式 继续 下一步
""".split()

_METHODS = r"""
([words, key]) => {
    const excluded = '[contenteditable],[class*="conversation" i],[class*="messageItem" i],'
                   + '[class*="nickname" i],input,textarea,script,style';
    const visible = el => {
        const b = el.getBoundingClientRect();
        return el.hasAttribute(key) && !el.closest(excluded) && b.width > 0 && b.height > 0 &&
            b.top < innerHeight && b.bottom > 0 && b.left < innerWidth && b.right > 0 &&
            el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true});
    };
    const normalize = value => value.replace(/[\s\u200b\ufeff]/gu, '');
    const heading = /^(身份验证|验证身份|安全验证|请选择验证方式|请选择验证身份的方式)$/;
    const titles = [...document.querySelectorAll('h1,h2,h3,h4,div,span,p,strong')]
        .filter(el => visible(el) && el.textContent.length <= 32 && heading.test(normalize(el.innerText)));
    const title = titles.find(el => {
        const b = el.getBoundingClientRect();
        const hit = document.elementFromPoint(b.x+b.width/2, b.y+b.height/2);
        return hit && (el.contains(hit) || hit.contains(el)) &&
               !titles.some(other => other!==el && el.contains(other));
    });
    if (!title) return [];
    const label = text => {
        // Only the method's line. The page may append a masked number or a hint.
        const value = normalize(text.trim().split(/[\n（(：:，,·•]/u, 1)[0])
            .replace(/[+\d*＊•●…-]+$/u,'').replace(/[>›》]+$/u,'');
        if (value.length<2 || value.length>32 || heading.test(value) ||
            !/(验证|人脸|刷脸|扫脸|实人|实名|身份|扫码|扫一扫|扫描|二维码|手机|短信|账号|帐号|设备|密码|邮件|邮箱|好友|申诉|识别|校验|授权|人工|第三方|其他方式|无法使用)/.test(value))
            return null;
        const matches = new Map([[0,'']]);
        for (let i=0; i<value.length; ++i) {
            if (!matches.has(i)) continue;
            for (const word of words)
                if (value.startsWith(word,i)) matches.set(i+word.length,matches.get(i)+word);
        }
        return matches.get(value.length) || null;
    };
    const top = title.getBoundingClientRect().bottom;
    // Walk from the heading to the smallest panel with visible method rows.
    for (let pane=title.parentElement; pane && pane!==document.body; pane=pane.parentElement) {
        if (pane.matches(excluded) || pane.querySelector('.conversationConversationItemwrapper')) break;
        const matches = [];
        for (const el of pane.querySelectorAll('button,a,li,label,div,p,span,strong,b,section')) {
            if (el.contains(title) || !visible(el) || el.textContent.length>180) continue;
            const b = el.getBoundingClientRect();
            if (b.top<top-2 || b.height>130 || b.width<15) continue;
            const hit = document.elementFromPoint(b.x+b.width/2, b.y+b.height/2);
            if (!hit || !(el.contains(hit) || hit.contains(el))) continue;
            const name=label(el.innerText);
            if (name) {
                const row = el.matches('button,[role=button],li,a') ||
                    (b.width>=150 && b.height>=35 && b.height<=96);
                matches.push({el,name,box:b,row});
            }
        }
        // Within a row prefer the full label over a nested fragment such as “验证”.
        matches.sort((a,b)=>b.name.length-a.name.length || Number(b.row)-Number(a.row) ||
                    a.box.height-b.box.height);
        const result=[];
        for (const candidate of matches) {
            if (result.some(m=>m.el.contains(candidate.el) || candidate.el.contains(m.el) ||
                Math.abs((m.box.top+m.box.bottom)-(candidate.box.top+candidate.box.bottom))<24))
                continue;
            result.push(candidate);
        }
        if (result.length) return result.length<=6 ? result : [];
        if (pane.matches('[role=dialog],[aria-modal=true]')) break;
    }
    return [];
}
"""

# Preserve Chromium's actual boxes, background colours and borders. Only ordinary
# HTML containers can paint. Neither page text nor attribute values leave the DOM.
_PREPARE = r"""
([key, captions, words]) => {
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

        const methods = (__METHODS__)([words,key]);
        const baseCount = captions.length;
        for (const m of methods) captions.push(m.name);
        const strong = `:not(#${key}):not(#${key}):not(#${key})`;
        const rules = [];
        for (const [index, caption] of captions.entries()) {
            if (index >= baseCount) {
                const target = methods[index-baseCount].el;
                for (const sub of target.querySelectorAll(`[${key}]`)) sub.setAttribute(key,'');
                target.setAttribute(key, String(index));
            } else {
                const matches = document.evaluate(
                    `//*[not(*) and count(text())=1 and normalize-space(.)='${caption}']`,
                    document, null, XPathResult.ORDERED_NODE_SNAPSHOT_TYPE, null);
                for (let i = 0; i < matches.snapshotLength; ++i) {
                    const el = matches.snapshotItem(i);
                    if (el.hasAttribute(key) && el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true}))
                        el.setAttribute(key, String(index));
                }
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
                    getComputedStyle(el, '::after').content !== (el.getAttribute(key) ?
                        JSON.stringify(captions[Number(el.getAttribute(key))]) : 'none'))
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
""".replace("__METHODS__", _METHODS)


def capture(page) -> bytes:
    """Return a CSS-pixel PNG, or fail closed without retrying unmasked."""
    session = page.context.new_cdp_session(page)
    key = "data-redact-" + secrets.token_hex(12)
    try:
        session.send("Emulation.setScriptExecutionDisabled", {"value": True})
        try:
            mask = page.evaluate_handle(_PREPARE, [key, _CAPTIONS, _WORDS])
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
