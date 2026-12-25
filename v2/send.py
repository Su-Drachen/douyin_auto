"""离线回归测试使用的置顶和会话逻辑。"""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import time
import unicodedata

from desktop import Desktop, ensure
import verify


ROW = ".conversationConversationItemwrapper"
PIN = "conversationConversationItemisStickOnTop"
SELECTED = "conversationConversationItemcurConversation"
TITLE = ".conversationConversationItemtitle"
HEADER = ".RightPanelHeadertitle"
EDITOR = '.messageEditorimChatEditorContainer [data-slate-editor="true"][contenteditable="true"]'
SEND = ".messageMsgInputinputAction .e2e-send-msg-btn"
BUBBLE = ".MessageItemTextisFromMe .MessageItemTextbubbleTextContent"

# 只返回和本次指定文字有关的计数、末条是否匹配，以及等待/失败标记。
COUNT = r"""(els, text) => {
    const rendered = els.filter(e => e.getClientRects().length);
    const matched = e => e.textContent === text;
    const last = rendered.at(-1);
    const area = last?.closest('.MessageItemTextisFromMe')?.parentElement?.parentElement;
    return {
        count: rendered.filter(matched).length,
        last: !!last && matched(last),
        pending: !!area?.querySelector('[class*="fail" i],[class*="sending" i],[class*="loading" i]')
    };
}"""

READ_DRAFT = r"""e => {
    const node = e.cloneNode(true);
    for (const img of node.querySelectorAll('img[alt]')) img.replaceWith(img.alt);
    for (const ph of node.querySelectorAll('[data-slate-placeholder=true]')) ph.remove();
    return node.textContent.replace(/[\u200b\ufeff]/g, '').replace(/\u00a0/g, ' ');
}"""


class Attempt:
    """只保存不含昵称、正文、会话凭据的操作标记，不确定时也拒绝再次发送。"""
    def __init__(self, root, request_id):
        self.path = Path(root) / (sha256(request_id.encode()).hexdigest() + ".once")

    def unused(self):
        ensure(not self.path.exists(), "本次操作已经尝试过，不会再次发送。")

    def reserve(self, before):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("x", encoding="utf-8") as f:
            f.write(f"before={before}\n")
            f.flush()
            os.fsync(f.fileno())


def validate_message(text):
    ensure(text and text.strip() and not any(
        unicodedata.category(ch) in ("Cc", "Cs", "Zp", "Zl") for ch in text
    ), "发送时请指定非空的单行消息。")


class NoPin(RuntimeError):
    """已加载的会话列表没有置顶。"""


def unique_pin(desktop):
    """一次读取同一帧的置顶数量、所在行和标题，绝不回退到普通第一行。"""
    desktop.guard()
    data = desktop.page.locator(ROW).evaluate_all("""(rows, {flag, title}) => {
        const pins = rows.filter(row => row.classList.contains(flag));
        const first = rows[0];
        const atTop = !!first && first.parentElement.dataset.index === '0'
            && first.getBoundingClientRect().top >= 0;
        const labels = pins.length === 1 ? pins[0].querySelectorAll(title) : [];
        const label = labels.length === 1 ? labels[0] : null;
        return {
            count: pins.length,
            atTop,
            first: pins[0] === first,
            name: label && label.getClientRects().length &&
                  getComputedStyle(label).visibility === 'visible' ? label.innerText.trim() : ''
        };
    }""", {"flag": PIN, "title": TITLE})
    ensure(data["atTop"], "列表未就绪或未在顶部，无法确认置顶好友。")
    if not data["count"]:
        raise NoPin("当前没有置顶好友。")
    ensure(data["count"] == 1, f"检测到 {data['count']} 个置顶会话，无法唯一选择。")
    ensure(data["first"], "置顶会话不在第一行，已停止。")
    ensure(data["name"] and not any(unicodedata.category(ch) in ("Cc", "Cs", "Zp", "Zl")
                                    for ch in data["name"]), "无法识别唯一置顶好友的完整名称。")
    return data["name"]


class Chat:
    @classmethod
    def from_pinned(cls, desktop, expected=None):
        friend = unique_pin(desktop)
        ensure(expected is None or expected == friend, "置顶好友与额外指定的名称不符。")
        return cls(desktop, friend)

    def __init__(self, desktop, friend):
        self.ui = desktop
        self.page = desktop.page
        self.friend = friend
        self.pin = self.page.locator(ROW + "." + PIN)
        self.editor = self.page.locator(EDITOR)
        self.arrow = self.page.locator(SEND)

    def check_pin(self):
        ensure(unique_pin(self.ui) == self.friend, "运行中置顶好友变化，已停止。")

    def check_recipient(self):
        self.check_pin()
        ensure(self.pin.evaluate("(el, flag) => el.classList.contains(flag)", SELECTED)
               and self.page.locator(HEADER).inner_text().strip() == self.friend,
               "选中行或右侧标题变化，已停止。")

    def check_chat(self):
        self.check_recipient()
        ensure(self.editor.count() == 1 and self.editor.is_visible()
               and self.arrow.count() == 1 and self.arrow.is_visible(),
               "无法定位唯一的输入框与发送按钮。")

    def select(self, *, identify_only=False):
        self.check_pin()
        self.ui.click(self.pin, self.check_pin)
        self.page.locator(HEADER).wait_for(state="visible", timeout=10000)
        self.page.wait_for_timeout(1200)
        self.check_recipient()
        print(f"唯一置顶好友「{self.friend}」，已核对选中行和会话标题。")
        if not identify_only:
            self.editor.wait_for(state="visible", timeout=10000)
            self.check_chat()

    def draft(self):
        return self.editor.evaluate(READ_DRAFT)

    def snapshot(self, text):
        return self.page.locator(BUBBLE).evaluate_all(COUNT, text)

    def baseline(self, text):
        self.check_chat()
        ensure(self.draft() == "", "有未发送草稿，不会覆盖。")
        start = self.snapshot(text)
        self.page.wait_for_timeout(1150)
        self.check_chat()
        ensure(start == self.snapshot(text) and not start["pending"], "已有消息状态不稳定。")
        print(f"操作前，本人发出的同文气泡有 {start['count']} 条。")
        return start

    def send_once(self, message, before, attempt):
        validate_message(message)
        attempt.unused()

        def check_empty():
            self.check_chat()
            ensure(self.draft() == "", "输入框有草稿，未输入。")

        check_empty()
        self.ui.click(self.editor, check_empty)
        self.page.wait_for_timeout(200)
        check_empty()
        self.ui.type_text(self.editor, message)
        self.page.wait_for_timeout(500)

        def check_draft():
            self.check_chat()
            ensure(self.draft() == message, "草稿与原文不一致，未点击发送。")
            ensure(self.snapshot(message) == before, "已有气泡发生变化，未点击发送。")

        check_draft()
        print("已逐字核对输入框内容。")
        self.ui.click(self.arrow, check_draft, before_click=lambda: attempt.reserve(before["count"]))
        print("已单击发送一次。后续仅核对，不重试。")

    def confirm_added(self, message, before):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            self.page.wait_for_timeout(450)
            self.check_chat()
            item = self.snapshot(message)
            if (item["count"] == before["count"] + 1 and item["last"]
                    and not item["pending"] and self.draft() == ""):
                return True
        return False


def perform(page, pid, args, attempt):
    page.set_default_timeout(3500)
    page.bring_to_front()
    page.goto("https://offline.invalid/chat", wait_until="commit", timeout=45000)
    ensure(verify.wait_for_page(page.context, False) == "ready", "请先完成登录验证。")
    ui = Desktop(page, pid, verify.is_chat)
    try:
        chat = Chat.from_pinned(ui, expected=args.friend)
    except NoPin as exc:
        print(f"{exc} 本次跳过，未打开任何会话。")
        return
    chat.select(identify_only=not args.send_once)
    if not args.send_once:
        print("仅识别完成。没有点击输入框或发送按钮。")
        return
    before = chat.baseline(args.message)
    chat.send_once(args.message, before, attempt)
    ensure(chat.confirm_added(args.message, before), "本次提交结果不明确，不会重发。")
    print("已观察到新增一条同文气泡和空输入框。")
    page.wait_for_timeout(3000)
    chat.check_chat()
    ensure(chat.draft() == "", "输入框内容变化，停止刷新。")
    page.reload(wait_until="commit", timeout=45000)
    ensure(verify.wait_for_page(page.context, False) == "ready", "刷新后聊天列表未就绪。")
    ui.calibrate()
    chat.select()
    ensure(chat.confirm_added(args.message, before), "刷新后无法确认新增消息。")
    page.wait_for_timeout(1500)
    chat.check_chat()
    result = chat.snapshot(args.message)
    print(f"刷新后，本人发出的同文气泡有 {result['count']} 条。")
    ensure(result["count"] == before["count"] + 1 and result["last"] and not result["pending"],
           "刷新后状态不稳定，无法确认。")
    print("网页核对通过。新增一条，刷新后仍可见，未确认对方收件或火花状态。")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--friend", help="可选。额外核对名称，不能覆盖当前的置顶选择。")
    parser.add_argument("--message", help="仅实际发送时需要提供单行正文。")
    parser.add_argument("--send-once", action="store_true")
    parser.add_argument("--request-id", help="本次操作标识，同一标识不能重复提交。")
    args = parser.parse_args(argv)
    if args.send_once:
        validate_message(args.message)
        ensure((args.request_id or "").strip(), "发送须提供 --request-id。")
    return args
