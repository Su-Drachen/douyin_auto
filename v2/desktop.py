"""V2 用 Win32 输入。浏览器只负责识别当前可见控件及操作结果。"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from windows_input import DesktopWindow, find_window, enable_dpi


def ensure(condition, reason):
    if not condition:
        raise RuntimeError(reason)


class Desktop:
    def __init__(self, page, pid, allowed, *, window_title=""):
        self.page = page
        self.allowed = allowed
        page.bring_to_front()
        hwnd = find_window(window_title, ("chrome.exe",), pid=pid)
        ensure(hwnd, "无法唯一定位 V2 的 Chromium 窗口。")
        self.win = DesktopWindow(hwnd)
        self.win.maximize()
        self.rect = self.win.rect()
        self.calibrate()

    def guard(self):
        self.win.guard()
        ensure(self.rect == self.win.rect(), "专用窗口位置改变，已停止。")
        ensure(len(self.page.context.pages) == 1 and self.allowed(self.page.url)
               and self.page.evaluate("document.hasFocus() && !document.hidden"),
               "窗口、当前页面或焦点有变化，已停止。")

    def calibrate(self):
        """用系统鼠标实际落点测量地址栏和窗口边框偏移。"""
        self.guard()
        x, y, w, h = self.rect
        x, y = x + w // 2, y + h // 2
        self.win.hover(x - 16, y)
        self.page.wait_for_timeout(120)
        self.page.evaluate("""() => {
            window.__v2point = null;
            addEventListener('mousemove', e => {
                window.__v2point = [e.clientX, e.clientY, devicePixelRatio];
            }, {once: true});
        }""")
        self.win.hover(x, y)
        cx, cy, self.scale = self.page.wait_for_function("window.__v2point", timeout=2500).json_value()
        self.origin = x - cx * self.scale, y - cy * self.scale

    def hover_target(self, element, validate):
        """移动到控件中心并核对命中。定位测试只调用此步，不点击。"""
        self.guard()
        box = element.bounding_box(timeout=2500)
        ensure(box and box["width"] > 2 and box["height"] > 2, "目标控件不可见。")
        x = round(self.origin[0] + self.scale * (box["x"] + box["width"] / 2))
        y = round(self.origin[1] + self.scale * (box["y"] + box["height"] / 2))
        self.win.hover(x, y)
        self.page.wait_for_timeout(120)
        validate()
        self.guard()
        ensure(element.evaluate("""e => {
            const r = e.getBoundingClientRect();
            const hit = document.elementFromPoint(r.x + r.width/2, r.y + r.height/2);
            return e.matches(':hover') && e.contains(hit);
        }""", timeout=1800), "鼠标未对准预期控件或控件被遮挡。")
        return x, y

    def click(self, element, validate, before_click=None):
        x, y = self.hover_target(element, validate)
        ensure(element.is_enabled(timeout=1800), "控件当前不可用。")
        if before_click is not None:
            before_click()
        self.win.click(x, y)

    def type_text(self, editor, text):
        self.guard()
        ensure(editor.evaluate("e => e === document.activeElement && e.isContentEditable"),
               "焦点未在聊天输入框内。")
        self.win.type_text(text)
