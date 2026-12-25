"""Windows 10/11 前台窗口输入。坐标均为屏幕物理像素，调用前先执行 enable_dpi()。"""

import ctypes as C
from ctypes import wintypes as W
import os
import time
import unicodedata


class DesktopError(RuntimeError):
    """无法确认操作安全或 Windows 拒绝了请求。"""


if os.name != "nt":
    raise DesktopError("桌面输入仅支持 Windows。")


class _Mouse(C.Structure):
    _fields_ = [
        ("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD),
        ("dwFlags", W.DWORD), ("time", W.DWORD), ("dwExtraInfo", C.c_size_t),
    ]


class _Key(C.Structure):
    _fields_ = [
        ("wVk", W.WORD), ("wScan", W.WORD), ("dwFlags", W.DWORD),
        ("time", W.DWORD), ("dwExtraInfo", C.c_size_t),
    ]


class _Payload(C.Union):
    _fields_ = [("mi", _Mouse), ("ki", _Key)]


class _Input(C.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("type", W.DWORD), ("data", _Payload)]


_user = C.WinDLL("user32", use_last_error=True)
_kernel = C.WinDLL("kernel32", use_last_error=True)
_EnumProc = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)


def _bind(func, result, *args):
    func.restype = result
    func.argtypes = args
    return func


_set_dpi = _bind(_user.SetProcessDpiAwarenessContext, W.BOOL, W.HANDLE)
_thread_dpi = _bind(_user.GetThreadDpiAwarenessContext, W.HANDLE)
_same_dpi = _bind(_user.AreDpiAwarenessContextsEqual, W.BOOL, W.HANDLE, W.HANDLE)
_window_dpi = _bind(_user.GetDpiForWindow, W.UINT, W.HWND)
_system_info = _bind(_user.SystemParametersInfoW, W.BOOL, W.UINT, W.UINT, C.c_void_p, W.UINT)
_enum = _bind(_user.EnumWindows, W.BOOL, _EnumProc, W.LPARAM)
_visible = _bind(_user.IsWindowVisible, W.BOOL, W.HWND)
_iconic = _bind(_user.IsIconic, W.BOOL, W.HWND)
_zoomed = _bind(_user.IsZoomed, W.BOOL, W.HWND)
_title = _bind(_user.GetWindowTextW, C.c_int, W.HWND, W.LPWSTR, C.c_int)
_class_name = _bind(_user.GetClassNameW, C.c_int, W.HWND, W.LPWSTR, C.c_int)
_thread_id = _bind(_user.GetWindowThreadProcessId, W.DWORD, W.HWND, W.LPDWORD)
_open = _bind(_kernel.OpenProcess, W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
_image = _bind(_kernel.QueryFullProcessImageNameW, W.BOOL, W.HANDLE, W.DWORD, W.LPWSTR, W.LPDWORD)
_close = _bind(_kernel.CloseHandle, W.BOOL, W.HANDLE)
_get_rect = _bind(_user.GetWindowRect, W.BOOL, W.HWND, C.POINTER(W.RECT))
_show = _bind(_user.ShowWindow, W.BOOL, W.HWND, C.c_int)
_position = _bind(_user.SetWindowPos, W.BOOL, W.HWND, W.HWND,
                  C.c_int, C.c_int, C.c_int, C.c_int, W.UINT)
_activate = _bind(_user.SetForegroundWindow, W.BOOL, W.HWND)
_foreground = _bind(_user.GetForegroundWindow, W.HWND)
_point_window = _bind(_user.WindowFromPoint, W.HWND, W.POINT)
_ancestor = _bind(_user.GetAncestor, W.HWND, W.HWND, W.UINT)
_key_state = _bind(_user.GetAsyncKeyState, W.SHORT, C.c_int)
_set_cursor = _bind(_user.SetCursorPos, W.BOOL, C.c_int, C.c_int)
_get_cursor = _bind(_user.GetCursorPos, W.BOOL, C.POINTER(W.POINT))
_send_input = _bind(_user.SendInput, W.UINT, W.UINT, C.POINTER(_Input), C.c_int)


def enable_dpi() -> None:
    """应在加载其他会初始化图形界面的模块之前调用。允许重复调用。"""
    per_monitor_v2 = -4
    _set_dpi(per_monitor_v2)
    if not _same_dpi(_thread_dpi(), per_monitor_v2):
        raise DesktopError("无法启用逐显示器 DPI 感知 V2，请在程序启动时先调用 enable_dpi()。")


def _xywh(r: W.RECT) -> tuple[int, int, int, int]:
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def work_area() -> tuple[int, int, int, int]:
    rect = W.RECT()
    if not _system_info(0x0030, 0, C.byref(rect), 0):  # SPI_GETWORKAREA
        raise DesktopError("读取主屏工作区失败。")
    return _xywh(rect)


def _pid(hwnd: int) -> int:
    pid = W.DWORD()
    return pid.value if _thread_id(hwnd, C.byref(pid)) else 0


def _browser(hwnd: int, processes: tuple[str, ...]) -> bool:
    cls = C.create_unicode_buffer(128)
    if not _class_name(hwnd, cls, len(cls)) or cls.value != "Chrome_WidgetWin_1":
        return False
    process = _open(0x1000, False, _pid(hwnd))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return False
    try:
        path = C.create_unicode_buffer(32768)
        length = W.DWORD(len(path))
        return bool(_image(process, 0, path, C.byref(length))) and (
            os.path.basename(path.value).lower() in processes
        )
    finally:
        _close(process)


def find_window(marker: str, processes=("chrome.exe", "msedge.exe"), *, pid=None) -> int:
    """只返回进程名正确且匹配唯一标题标记或指定 PID 的 Chromium 窗口。"""
    if not isinstance(marker, str) or (not marker.strip() and not pid):
        return 0
    matches = []
    title = C.create_unicode_buffer(32768)

    @_EnumProc
    def visit(hwnd, _):
        if _visible(hwnd) and (pid is None or pid == _pid(hwnd)) and _title(hwnd, title, len(title)):
            if marker in title.value and _browser(hwnd, processes):
                matches.append(hwnd)
        return True

    return matches[0] if _enum(visit, 0) and len(matches) == 1 else 0


def _check_escape() -> None:
    if _key_state(0x1B) & 0x8000:
        raise DesktopError("检测到 Esc，操作已停止。")


def _check_idle() -> None:
    # 鼠标五键、Shift、Ctrl、Alt、左右 Windows 键。
    if any(_key_state(vk) & 0x8000 for vk in (1, 2, 4, 5, 6, 16, 17, 18, 91, 92)):
        raise DesktopError("检测到鼠标按键或修饰键被按下，操作已停止。")


def _send(events: list[_Input]) -> None:
    count = len(events)
    batch = (_Input * count)(*events)
    if _send_input(count, batch, C.sizeof(_Input)) != count:
        raise DesktopError("Windows 未能完整提交输入，已停止。请检查窗口权限和按键状态。")


class DesktopWindow:
    def __init__(self, hwnd: int):
        if not isinstance(hwnd, int) or hwnd <= 0 or not _visible(hwnd):
            raise DesktopError("未找到可见的目标窗口。")
        self.hwnd = hwnd
        self._pid = _pid(hwnd)
        if not self._pid:
            raise DesktopError("无法识别目标窗口所属的进程。")

    def _check_window(self) -> None:
        _check_escape()
        if not _visible(self.hwnd) or _pid(self.hwnd) != self._pid:
            raise DesktopError("目标窗口已关闭、隐藏或发生变化。")

    def guard(self) -> None:
        self._check_window()
        if _iconic(self.hwnd) or _foreground() != self.hwnd:
            raise DesktopError("目标窗口失去前台焦点，操作已停止。")

    def title(self) -> str:
        self._check_window()
        buf = C.create_unicode_buffer(1024)
        if not _title(self.hwnd, buf, len(buf)):
            raise DesktopError("窗口没有可识别的标题。")
        return buf.value

    def maximize(self) -> None:
        """锁定到主屏最大化布局，前台激活被拒绝时留时间手动切换。"""
        self._check_window()
        if _iconic(self.hwnd) or not _zoomed(self.hwnd):
            _show(self.hwnd, 3)
        if _foreground() != self.hwnd and not _activate(self.hwnd):
            # Windows Shell 的标准激活方式，不发送任何模拟按键。
            from comtypes.client import CreateObject
            CreateObject("WScript.Shell", dynamic=True).AppActivate(self._pid)
            time.sleep(0.2)
        if _foreground() != self.hwnd:
            time.sleep(0.6)
        if _foreground() != self.hwnd:
            print("请在 8 秒内切到已打开的目标浏览器窗口。", flush=True)
            for _ in range(80):
                self._check_window()
                if _foreground() == self.hwnd:
                    break
                time.sleep(0.1)
        time.sleep(0.4)
        self.guard()
        if not _zoomed(self.hwnd):
            raise DesktopError("无法固定最大化窗口。")

    def rect(self) -> tuple[int, int, int, int]:
        self._check_window()
        rect = W.RECT()
        if not _get_rect(self.hwnd, C.byref(rect)):
            raise DesktopError("读取窗口位置失败。")
        return _xywh(rect)

    def dpi(self) -> int:
        self._check_window()
        dpi = _window_dpi(self.hwnd)
        if not dpi:
            raise DesktopError("读取窗口 DPI 失败。")
        return dpi

    def fit(self, width: int, height: int) -> None:
        self._check_window()
        left, top, w, h = work_area()
        if not (type(width) is int and type(height) is int and 0 < width <= w and 0 < height <= h):
            raise DesktopError(f"请求的窗口尺寸无法放入主屏工作区（{w} × {h} 像素）。")
        x, y = left + (w - width) // 2, top + (h - height) // 2
        if _iconic(self.hwnd):
            _show(self.hwnd, 9)  # SW_RESTORE，最小化之前可能处于最大化状态
        if _zoomed(self.hwnd):
            _show(self.hwnd, 9)
        # 跨屏时浏览器可能先按新 DPI 调整尺寸，待布局稳定后再核对一次。
        for _ in range(2):
            self._check_window()
            if not _position(self.hwnd, None, x, y, width, height, 0x0014):  # NOZORDER | NOACTIVATE
                raise DesktopError("Windows 无法调整目标窗口。")
            time.sleep(0.1)
            if self.rect() == (x, y, width, height) and not _zoomed(self.hwnd):
                break
        else:
            raise DesktopError("浏览器未能按指定的物理像素尺寸和位置显示。")
        if _foreground() != self.hwnd and not _activate(self.hwnd):
            raise DesktopError("Windows 拒绝切换前台窗口，请手动激活目标窗口后再试。")
        self.guard()

    def _check_point(self, x: int, y: int) -> None:
        self.guard()
        _check_idle()
        left, top, w, h = self.rect()
        if not (type(x) is int and type(y) is int and left <= x < left + w and top <= y < top + h):
            raise DesktopError("鼠标坐标不在目标窗口内。")
        hit = _point_window(W.POINT(x, y))
        if not hit or _ancestor(hit, 2) != self.hwnd:  # GA_ROOT
            raise DesktopError("目标位置被其他窗口遮挡，操作已停止。")

    def hover(self, x: int, y: int) -> None:
        self._check_point(x, y)
        if not _set_cursor(x, y):
            raise DesktopError("Windows 无法移动鼠标。")
        self._check_point(x, y)
        point = W.POINT()
        if not _get_cursor(C.byref(point)) or (point.x, point.y) != (x, y):
            raise DesktopError("鼠标未停在目标位置，操作已停止。")

    def click(self, x: int, y: int) -> None:
        events = [_Input(type=0, mi=_Mouse(dwFlags=flag)) for flag in (0x0002, 0x0004)]
        self.hover(x, y)
        self.guard()
        _send(events)

    def type_text(self, text: str) -> None:
        if not isinstance(text, str) or any(
            unicodedata.category(ch) in {"Cc", "Cs", "Zl", "Zp"} for ch in text
        ):
            raise DesktopError("输入须为单行文本，不能包含控制字符或无效的 Unicode 字符。")
        for ch in text:
            # 一个码点的高低代理项放进同一批，依序发送 UNICODE 按下和抬起。
            units = memoryview(ch.encode("utf-16-le")).cast("H")
            events = [
                _Input(type=1, ki=_Key(wScan=unit, dwFlags=flag))
                for unit in units for flag in (0x0004, 0x0006)
            ]
            self.guard()
            _check_idle()
            _send(events)
