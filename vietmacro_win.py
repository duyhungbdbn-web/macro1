import os
import re
import sys
import json
import time
import threading
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext

if sys.platform.startswith("win"):
    import ctypes
    from ctypes import wintypes
else:
    ctypes = None
    wintypes = None

try:
    import pyautogui
    pyautogui.FAILSAFE = True
except Exception:
    pyautogui = None

try:
    from PIL import ImageGrab, ImageTk, Image, ImageDraw
except Exception:
    ImageGrab = None
    ImageTk = None
    Image = None
    ImageDraw = None

try:
    from pynput import mouse, keyboard
except Exception:
    mouse = None
    keyboard = None


DEFAULT_SCRIPT = """# Kịch bản mẫu VietMacro Studio cho Windows (v4.9)
# - Nhấn F12 (hoặc phím dừng trong Cài đặt) ở BẤT KỲ CỬA SỔ/TAB NÀO để dừng khẩn cấp.
# - Bấm "Tìm hình ảnh" -> "Chụp vùng ảnh" để khoanh vùng trực tiếp trên màn hình.
# - Bấm "Kiểm tra" để rà thiếu NHAN hoặc mất ảnh mẫu trước khi chạy.

NHAN BUOC_1
CHUYEN_CUA_SO "DuLieu" cho_sau_ms=400 loi=mo_lai cua_so="DuLieu" nhan=BUOC_1 thu_lai=2
CHO 500
GHI_LOG "Sẵn sàng chạy kịch bản v4.9."
"""

SETTINGS_FILE = os.path.join(os.path.expanduser("~"), ".vietmacro_settings.json")
CAPTURE_DIR = os.path.join(os.path.expanduser("~"), "VietMacroCaptures")

DEFAULT_SETTINGS = {
    "repeat": "1",
    "speed": "1.0",
    "step_delay_ms": "150",
    "hotkeys": {
        "new": "Control-n",
        "open": "Control-o",
        "save": "Control-s",
        "record": "Control-q",
        "play": "Control-p",
        "click": "F9",
        "stop": "F12",
    },
}

COLORS = {
    "bg": "#F1F5F9",
    "panel": "#FFFFFF",
    "toolbar": "#E2E8F0",
    "text": "#0F172A",
    "muted": "#475569",
    "border": "#CBD5E1",
    "home": "#2563EB",
    "home_hover": "#1D4ED8",
    "pause": "#475569",
    "pause_hover": "#334155",
    "stop": "#DC2626",
    "stop_hover": "#B91C1C",
    "click": "#059669",
    "click_hover": "#047857",
    "key": "#7C3AED",
    "key_hover": "#6D28D9",
    "win": "#D97706",
    "win_hover": "#B45309",
    "file": "#0284C7",
    "file_hover": "#0369A1",
    "web": "#0D9488",
    "web_hover": "#0F766E",
    "img": "#4F46E5",
    "img_hover": "#4338CA",
    "err": "#EA580C",
    "err_hover": "#C2410C",
    "check": "#0F766E",
    "check_hover": "#115E59",
    "cfg": "#334155",
    "cfg_hover": "#1E293B",
    "editor_bg": "#FFFFFF",
    "editor_fg": "#0F172A",
    "log_bg": "#1E293B",
    "log_fg": "#CBD5E1",
}

KNOWN_COMMANDS = {
    "NHAN", "KET_THUC", "KET_THUC_LAP", "CHO", "CHUYEN_CUA_SO",
    "DI_CHUYEN_CHUOT", "NHAP_CHUOT", "TIM_HINH_VA_CLICK", "TIM_HINH_MO_TAB",
    "GO_VAN_BAN", "NHAN_PHIM", "TO_HOP_PHIM", "MO_THU_MUC", "MO_TEP",
    "MO_FILE", "MO_UNG_DUNG", "MO_TRANG_WEB", "GAN", "GHI_LOG",
}

COMMON_SINGLE_KEYS = [
    "ENTER", "TAB", "SPACE", "ESC", "BACKSPACE", "DELETE",
    "UP", "DOWN", "LEFT", "RIGHT", "HOME", "END", "PAGEUP", "PAGEDOWN",
    "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12",
]

COMMON_COMBOS = [
    "CTRL+A", "CTRL+C", "CTRL+V", "CTRL+X", "CTRL+Z", "CTRL+Y", "CTRL+S",
    "CTRL+F", "CTRL+H", "CTRL+T", "CTRL+W", "CTRL+L", "CTRL+SHIFT+T",
    "ALT+TAB", "ALT+F4", "SHIFT+TAB", "WIN+D", "WIN+E",
]

HOTKEY_CHOICES = [
    "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12",
    "Control-n", "Control-o", "Control-s", "Control-q", "Control-p",
    "Alt-F4", "Pause", "Escape",
]


class StepExecutionError(RuntimeError):
    pass


def _safe_int(val, default=0):
    try:
        return int(float(val))
    except Exception:
        return default


def _safe_float(val, default=0.0):
    try:
        return float(val)
    except Exception:
        return default


def load_settings():
    data = {
        "repeat": DEFAULT_SETTINGS["repeat"],
        "speed": DEFAULT_SETTINGS["speed"],
        "step_delay_ms": DEFAULT_SETTINGS["step_delay_ms"],
        "hotkeys": dict(DEFAULT_SETTINGS["hotkeys"]),
    }
    try:
        if os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                data["repeat"] = str(raw.get("repeat", data["repeat"]))
                data["speed"] = str(raw.get("speed", data["speed"]))
                data["step_delay_ms"] = str(raw.get("step_delay_ms", data["step_delay_ms"]))
                hk = raw.get("hotkeys", {})
                if isinstance(hk, dict):
                    for k, v in DEFAULT_SETTINGS["hotkeys"].items():
                        val = str(hk.get(k, v)).strip()
                        if val:
                            data["hotkeys"][k] = val
    except Exception:
        pass
    return data


def save_settings(data):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def hotkey_to_tk_sequence(hk_str):
    s = (hk_str or "").strip().strip("<>")
    if not s:
        return None
    parts = s.split("-")
    if len(parts) == 1 and parts[0].lower() in ("ctrl", "control", "alt", "shift"):
        return None
    if len(parts) >= 2:
        mods = []
        for m in parts[:-1]:
            ml = m.lower()
            if ml in ("ctrl", "control"):
                mods.append("Control")
            elif ml == "alt":
                mods.append("Alt")
            elif ml == "shift":
                mods.append("Shift")
            else:
                mods.append(m)
        key = parts[-1]
        return f"<{'-'.join(mods)}-{key.lower() if len(key) == 1 else key}>"
    return f"<{s}>"


def hotkey_to_pynput_key(hk_str):
    if not keyboard:
        return None
    s = (hk_str or "").strip().strip("<>").lower()
    if "-" in s:
        return None
    mapping = {f"f{i}": getattr(keyboard.Key, f"f{i}", None) for i in range(1, 21)}
    mapping.update({
        "esc": keyboard.Key.esc,
        "escape": keyboard.Key.esc,
        "pause": keyboard.Key.pause,
        "space": keyboard.Key.space,
        "tab": keyboard.Key.tab,
        "enter": keyboard.Key.enter,
    })
    return mapping.get(s)


def make_color_button(parent, text, bg, hover_bg, command, fg="#FFFFFF", padx=9, pady=5, font=("Segoe UI", 9, "bold")):
    btn = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground=hover_bg,
        activeforeground=fg,
        relief=tk.FLAT,
        bd=0,
        padx=padx,
        pady=pady,
        font=font,
        cursor="hand2",
        highlightthickness=0,
    )
    btn.bind("<Enter>", lambda _e: btn.configure(bg=hover_bg))
    btn.bind("<Leave>", lambda _e: btn.configure(bg=bg))
    return btn


def build_command_icon_photo(kind):
    """Tạo icon 16x16 gọn gàng giống thanh Command (chuột, bàn phím, thư mục, ảnh, đồng hồ, cờ)."""
    if not Image or not ImageTk or not ImageDraw:
        return None
    size = 16
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    if kind == "mouse":
        d.rounded_rectangle([4, 1, 12, 14], radius=4, fill="#E2E8F0", outline="#334155", width=1)
        d.line([8, 2, 8, 7], fill="#059669", width=2)
    elif kind == "keyboard":
        d.rounded_rectangle([1, 4, 15, 12], radius=2, fill="#EDE9FE", outline="#5B21B6", width=1)
        for y in (6, 8, 10):
            for x in (3, 6, 9, 12):
                d.rectangle([x, y, x + 1, y + 1], fill="#4C1D95")
    elif kind == "window":
        # Biểu tượng thư mục / cửa sổ gọn
        d.polygon([(1, 4), (6, 4), (7, 6), (14, 6), (14, 13), (1, 13)], fill="#FDE68A", outline="#B45309")
        d.rectangle([1, 6, 14, 13], fill="#F59E0B", outline="#B45309")
    elif kind == "image":
        d.rectangle([1, 2, 15, 14], fill="#EEF2FF", outline="#4338CA", width=1)
        d.ellipse([10, 4, 13, 7], fill="#F59E0B")
        d.polygon([(2, 13), (6, 8), (9, 11), (12, 7), (14, 13)], fill="#4F46E5")
    elif kind == "delay":
        d.polygon([(3, 2), (13, 2), (8, 8)], fill="#F59E0B", outline="#92400E")
        d.polygon([(3, 14), (13, 14), (8, 8)], fill="#FBBF24", outline="#92400E")
    elif kind == "label":
        d.rectangle([3, 2, 5, 14], fill="#DC2626")
        d.polygon([(5, 2), (14, 5), (5, 8)], fill="#EF4444")
    elif kind == "file":
        d.polygon([(3, 1), (10, 1), (13, 4), (13, 15), (3, 15)], fill="#E0F2FE", outline="#0369A1")
    elif kind == "web":
        d.ellipse([2, 2, 14, 14], fill="#CCFBF1", outline="#0F766E", width=1)
        d.line([2, 8, 14, 8], fill="#0F766E", width=1)
        d.line([8, 2, 8, 14], fill="#0F766E", width=1)
    else:
        d.rounded_rectangle([2, 2, 14, 14], radius=3, fill="#E2E8F0", outline="#475569")

    return ImageTk.PhotoImage(img)


def list_open_windows():
    titles = []
    if not sys.platform.startswith("win") or ctypes is None:
        return titles

    user32 = ctypes.windll.user32
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    ignore_exact = {
        "Program Manager",
        "Settings",
        "Windows Input Experience",
        "Microsoft Text Input Application",
    }

    def enum_cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if title and title not in ignore_exact and title not in titles:
            titles.append(title)
        return True

    user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    return titles


def activate_window_by_title(query_title):
    if not sys.platform.startswith("win") or ctypes is None:
        return False, "Chỉ hỗ trợ trên Windows"

    target = query_title.strip().lower()
    if not target:
        return False, "Tên cửa sổ trống"

    user32 = ctypes.windll.user32
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    found = {"hwnd": None, "title": ""}

    def enum_cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if title and target in title.lower():
            found["hwnd"] = hwnd
            found["title"] = title
            return False
        return True

    user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    hwnd = found["hwnd"]
    if not hwnd:
        return False, ""

    user32.ShowWindow(hwnd, 9 if user32.IsIconic(hwnd) else 5)
    user32.keybd_event(0x12, 0, 0, 0)
    try:
        user32.SetForegroundWindow(hwnd)
    finally:
        user32.keybd_event(0x12, 0, 2, 0)
    return True, found["title"]


def set_clipboard_unicode_win(text):
    if not sys.platform.startswith("win") or ctypes is None:
        return False
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]

    raw = (text + "\x00").encode("utf-16-le")
    h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(raw))
    if not h_mem:
        return False
    ptr = kernel32.GlobalLock(h_mem)
    if not ptr:
        kernel32.GlobalFree(h_mem)
        return False
    ctypes.memmove(ptr, raw, len(raw))
    kernel32.GlobalUnlock(h_mem)

    if not user32.OpenClipboard(None):
        kernel32.GlobalFree(h_mem)
        return False
    try:
        user32.EmptyClipboard()
        user32.SetClipboardData(CF_UNICODETEXT, h_mem)
        return True
    finally:
        user32.CloseClipboard()


def _extract_error_policy(rest):
    policy = {
        "loi": "dung",
        "thu_lai": 0,
        "cho_thu_lai_ms": 800.0,
        "nhan": "",
        "cua_so": "",
        "duong_dan": "",
        "sau_loi": "",
    }
    kept = []
    for tok in rest:
        if "=" in tok and tok.split("=", 1)[0].strip() in policy:
            k, v = tok.split("=", 1)
            k
