import os
import re
import sys
import json
import time
import threading
import webbrowser
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, scrolledtext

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
    from PIL import ImageGrab
except Exception:
    ImageGrab = None

try:
    from pynput import mouse, keyboard
except Exception:
    mouse = None
    keyboard = None


DEFAULT_SCRIPT = """# Kịch bản mẫu VietMacro Studio cho Windows (v4.8)
# - Nhấn F9 (hoặc nút Bắt tọa độ) để chèn NHAP_CHUOT tại vị trí chuột hiện tại.
# - Nhấn F12 ở BẤT KỲ CỬA SỔ NÀO để dừng khẩn cấp.
# - Dùng "Kiểm tra" để rà lỗi thiếu NHAN, sai tham số hoặc mất ảnh mẫu.

NHAN BUOC_1
CHUYEN_CUA_SO "DuLieu" cho_sau_ms=400 loi=mo_lai cua_so="DuLieu" nhan=BUOC_1 thu_lai=2
# TIM_HINH_VA_CLICK mau_anh="nut.png" loi=dong_popup nhan=BUOC_1 thu_lai=2 cho_thu_lai_ms=800
GO_VAN_BAN "Xin chào VietMacro" che_do=dan_clipboard cho_sau_ms=200
GHI_LOG "Sẵn sàng chạy kịch bản v4.8."
"""

SETTINGS_FILE = os.path.join(os.path.expanduser("~"), ".vietmacro_settings.json")
CAPTURE_DIR = os.path.join(os.path.expanduser("~"), "VietMacroCaptures")

DEFAULT_SETTINGS = {
    "repeat": "1",
    "speed": "1.0",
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
    "img": "#4F46E5",
    "img_hover": "#4338CA",
    "err": "#EA580C",
    "err_hover": "#C2410C",
    "check": "#0F766E",
    "check_hover": "#115E59",
    "cfg": "#334155",
    "cfg_hover": "#1E293B",
    "editor_bg": "#0F172A",
    "editor_fg": "#E2E8F0",
    "log_bg": "#1E293B",
    "log_fg": "#CBD5E1",
}

KNOWN_COMMANDS = {
    "NHAN", "KET_THUC", "KET_THUC_LAP", "CHO", "CHUYEN_CUA_SO",
    "DI_CHUYEN_CHUOT", "NHAP_CHUOT", "TIM_HINH_VA_CLICK", "TIM_HINH_MO_TAB",
    "GO_VAN_BAN", "NHAN_PHIM", "TO_HOP_PHIM", "MO_THU_MUC", "MO_TEP",
    "MO_TRANG_WEB", "GAN_BIEN", "GHI_LOG",
}


class StepExecutionError(RuntimeError):
    pass


def _safe_float(val, default=0.0):
    try:
        return float(val)
    except Exception:
        return default


def _safe_int(val, default=0):
    try:
        return int(float(val))
    except Exception:
        return default


def load_settings():
    data = {
        "repeat": DEFAULT_SETTINGS["repeat"],
        "speed": DEFAULT_SETTINGS["speed"],
        "hotkeys": dict(DEFAULT_SETTINGS["hotkeys"]),
    }
    try:
        if os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                data["repeat"] = str(raw.get("repeat", data["repeat"]))
                data["speed"] = str(raw.get("speed", data["speed"]))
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


class RoundedButton(tk.Canvas):
    def __init__(
        self,
        parent,
        text,
        bg,
        hover_bg,
        command,
        fg="#FFFFFF",
        radius=8,
        padx=10,
        pady=5,
        font=("Segoe UI", 9, "bold"),
    ):
        self._bg = bg
        self._hover_bg = hover_bg
        self._press_bg = hover_bg
        self._fg = fg
        self._radius = radius
        self._padx = padx
        self._pady = pady
        self._command = command
        self._font = tkfont.Font(font=font)
        self._text = text

        parent_bg = COLORS["toolbar"]
        try:
            parent_bg = parent.cget("bg")
        except Exception:
            pass

        w, h = self._calc_size(text)
        super().__init__(
            parent,
            width=w,
            height=h,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._draw(self._bg, offset_y=0)
        self.bind("<Enter>", lambda _e: self._draw(self._hover_bg))
        self.bind("<Leave>", lambda _e: self._draw(self._bg))
        self.bind("<ButtonPress-1>", lambda _e: self._draw(self._press_bg, offset_y=1))
        self.bind("<ButtonRelease-1>", self._on_release)

    def _calc_size(self, text):
        text_w = self._font.measure(text)
        text_h = self._font.metrics("linespace")
        return max(self._radius * 2 + 12, text_w + self._padx * 2), max(self._radius * 2 + 8, text_h + self._pady * 2)

    def _round_rect(self, x1, y1, x2, y2, r, **kwargs):
        r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)
        return [
            self.create_arc(x1, y1, x1 + 2 * r, y1 + 2 * r, start=90, extent=90, style="pieslice", **kwargs),
            self.create_arc(x2 - 2 * r, y1, x2, y1 + 2 * r, start=0, extent=90, style="pieslice", **kwargs),
            self.create_arc(x1, y2 - 2 * r, x1 + 2 * r, y2, start=180, extent=90, style="pieslice", **kwargs),
            self.create_arc(x2 - 2 * r, y2 - 2 * r, x2, y2, start=270, extent=90, style="pieslice", **kwargs),
            self.create_rectangle(x1 + r, y1, x2 - r, y2, **kwargs),
            self.create_rectangle(x1, y1 + r, x2, y2 - r, **kwargs),
        ]

    def _draw(self, fill_color, offset_y=0):
        self.delete("all")
        w = int(self["width"])
        h = int(self["height"])
        self._round_rect(1, 1, w - 1, h - 1, self._radius, fill=fill_color, outline=fill_color)
        self.create_text(w / 2, h / 2 + offset_y, text=self._text, fill=self._fg, font=self._font)

    def configure(self, cnf=None, **kw):
        changed = False
        if "text" in kw:
            self._text = kw.pop("text")
            changed = True
        if "bg" in kw:
            self._bg = kw.pop("bg")
            changed = True
        if "hover_bg" in kw:
            self._hover_bg = kw.pop("hover_bg")
            changed = True
        super().configure(cnf, **kw)
        if changed:
            w, h = self._calc_size(self._text)
            super().configure(width=w, height=h)
            self._draw(self._bg)

    config = configure

    def _on_release(self, e):
        w = int(self["width"])
        h = int(self["height"])
        inside = 0 <= e.x <= w and 0 <= e.y <= h
        self._draw(self._hover_bg if inside else self._bg)
        if inside and callable(self._command):
            self._command()


def make_color_button(parent, text, bg, hover_bg, command, **kwargs):
    return RoundedButton(parent, text=text, bg=bg, hover_bg=hover_bg, command=command, **kwargs)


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

    data = (text + "\x00").encode("utf-16-le")
    h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h_mem:
        return False
    ptr = kernel32.GlobalLock(h_mem)
    if not ptr:
        kernel32.GlobalFree(h_mem)
        return False
    ctypes.memmove(ptr, data, len(data))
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
            k = k.strip()
            v = v.strip().strip('"')
            if k == "thu_lai":
                policy[k] = max(0, _safe_int(v, 0))
            elif k == "cho_thu_lai_ms":
                policy[k] = max(0.0, _safe_float(v, 800.0))
            elif k in ("loi", "sau_loi"):
                policy[k] = v.lower()
            else:
                policy[k] = v
        else:
            kept.append(tok)
    return kept, policy


class MacroEngine:
    def __init__(self, log_callback, status_callback, on_finish_callback):
        self.log = log_callback
        self.set_status = status_callback
        self.on_finish = on_finish_callback
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.pause_event.set()
        self.is_running = False
        self.variables = {}

    def _release_modifiers(self):
        if not pyautogui:
            return
        for k in ("ctrl", "alt", "shift", "win"):
            try:
                pyautogui.keyUp(k)
            except Exception:
                pass

    def stop(self):
        if self.is_running:
            self.log("Đã nhận lệnh DỪNG KHẨN CẤP!")
        self.stop_event.set()
        self.pause_event.set()
        self._release_modifiers()

    def toggle_pause(self):
        if not self.is_running:
            return
        if self.pause_event.is_set():
            self.pause_event.clear()
            self._release_modifiers()
            self.set_status("Trạng thái: Đang tạm dừng")
            self.log("Đã tạm dừng kịch bản.")
        else:
            self.pause_event.set()
            self.set_status("Trạng thái: Đang chạy...")
            self.log("Đã tiếp tục kịch bản.")

    def _wait_interruptible(self, seconds):
        end_time = time.time() + max(0.0, seconds)
        while time.time() < end_time:
            if self.stop_event.is_set():
                return False
            self.pause_event.wait(timeout=0.05)
        return not self.stop_event.is_set()

    def _interpolate(self, text):
        def repl(match):
            var_name = match.group(1).strip()
            return str(self.variables.get(var_name, f"{{{{{var_name}}}}}"))
        return re.sub(r"\{\{([^}]+)\}\}", repl, text)

    def _parse_kv(self, tokens):
        params = {}
        for tok in tokens:
            if "=" in tok:
                k, v = tok.split("=", 1)
                v = v.strip()
                if len(v) >= 2 and v.startswith('"') and v.endswith('"'):
                    v = v[1:-1]
                params[k.strip()] = v
        return params

    def _normalize_line(self, line):
        clean = lambda m: m.group(1).strip().strip('"').strip("'")
        rules = [
            (r"^(?:mở thư mục|mo thu muc|mở folder|mo folder)\s*:\s*(.+)$", "MO_THU_MUC"),
            (r"^(?:mở tệp|mo tep|mở file|mo file|mở ứng dụng|mo ung dung)\s*:\s*(.+)$", "MO_TEP"),
            (r"^(?:chuyển cửa sổ|chuyen cua so|chọn cửa sổ|chon cua so)\s*:\s*(.+)$", "CHUYEN_CUA_SO"),
            (r"^(?:mở web|mở trang web|mo web|mo trang web)\s*:\s*(.+)$", "MO_TRANG_WEB"),
        ]
        for pat, cmd in rules:
            m = re.match(pat, line, flags=re.IGNORECASE)
            if m:
                return f'{cmd} "{clean(m)}"'
        m_wait = re.match(r"^(?:chờ|cho)\s+(\d+(?:\.\d+)?)\s*(?:ms)?$", line, flags=re.IGNORECASE)
        if m_wait:
            return "CHO " + m_wait.group(1)
        return line

    def _open_windows_target(self, target_path):
        clean_path = os.path.normpath(target_path.strip())
        if not clean_path:
            raise ValueError("Đường dẫn trống.")
        if sys.platform.startswith("win"):
            os.startfile(clean_path)
        else:
            webbrowser.open(clean_path)

    def _find_image_on_screen(self, img_path, timeout_ms=5000, confidence=0.8):
        if not pyautogui:
            self.log("[CẢNH BÁO] Chưa cài thư viện pyautogui.")
            return None
        if not os.path.exists(img_path):
            raise StepExecutionError(f"Không tìm thấy tệp ảnh mẫu: {img_path}")

        deadline = time.time() + max(0.2, _safe_float(timeout_ms, 5000) / 1000.0)
        use_conf = True
        while time.time() <= deadline:
            if self.stop_event.is_set():
                return None
            self.pause_event.wait(timeout=0.05)
            try:
                loc = (
                    pyautogui.locateCenterOnScreen(img_path, confidence=_safe_float(confidence, 0.8))
                    if use_conf
                    else pyautogui.locateCenterOnScreen(img_path)
                )
                if loc is not None:
                    return (int(loc.x), int(loc.y))
            except TypeError:
                use_conf = False
                self.log("[LƯU Ý] Chưa có opencv-python, chuyển sang khớp ảnh chính xác.")
            except Exception:
                pass
            self._wait_interruptible(0.25)
        return None

    def _press_combo_safe(self, combo_str, speed):
        keys = [k.strip().lower() for k in combo_str.split("+") if k.strip()]
        if not keys or not pyautogui:
            return
        alias_map = {
            "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift",
            "win": "win", "windows": "win", "del": "delete", "esc": "escape",
            "return": "enter", "pgup": "pageup", "pgdn": "pagedown",
        }
        norm_keys = [alias_map.get(k, k) for k in keys]
        mods = norm_keys[:-1]
        main_key = norm_keys[-1]
        step_delay = max(0.015, 0.025 / speed)
        try:
            for m in mods:
                pyautogui.keyDown(m)
                time.sleep(step_delay)
            pyautogui.press(main_key)
            time.sleep(step_delay)
        finally:
            for m in reversed(mods):
                try:
                    pyautogui.keyUp(m)
                except Exception:
                    pass

    def _recover_from_error(self, line_no, idx, policy, retry_counts, labels, speed):
        mode = policy["loi"]
        self._release_modifiers()

        if mode == "bo_qua":
            self.log(f"[Phục hồi] Bỏ qua dòng {line_no}, chạy tiếp.")
            return idx + 1, False

        if mode in ("dong_popup", "mo_lai", "nhay"):
            used = retry_counts.get(idx, 0)
            max_retry = policy["thu_lai"]
            if max_retry > 0 and used >= max_retry:
                self.log(f"[Phục hồi] Đã vượt quá {max_retry} lần thử lại. Dừng kịch bản.")
                return idx, True
            retry_counts[idx] = used + 1

            if mode == "dong_popup":
                self.log(f"[Phục hồi] Thử đóng popup (Esc) lần {retry_counts[idx]}...")
                if pyautogui:
                    pyautogui.press("escape")
            elif mode == "mo_lai":
                win_title = self._interpolate(policy["cua_so"]).strip()
                target_path = self._interpolate(policy["duong_dan"]).strip()
                if win_title:
                    ok, matched = activate_window_by_title(win_title)
                    if ok:
                        self.log(f"[Phục hồi] Đã chuyển về cửa sổ: {matched}")
                    elif target_path:
                        self._open_windows_target(target_path)
                elif target_path:
                    self._open_windows_target(target_path)

            self._wait_interruptible((policy["cho_thu_lai_ms"] / 1000.0) / speed)
            if policy["sau_loi"] == "dung":
                return idx, True
            if policy["nhan"] in labels:
                return labels[policy["nhan"]], False
            return idx, False

        self.log("[Phục hồi] Dừng kịch bản ngay.")
        return idx, True

    def run_script(self, script_text, repeat_count=1, speed=1.0):
        self.stop_event.clear()
        self.pause_event.set()
        self.is_running = True
        self.variables = {}
        speed = max(0.1, _safe_float(speed, 1.0))

        lines, labels = [], {}
        for ln in script_text.splitlines():
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            norm = self._normalize_line(s)
            lines.append(norm)
            parts = re.findall(r'"[^"]*"|\S+', norm)
            if parts and parts[0].upper() == "NHAN" and len(parts) >= 2:
                labels[parts[1].strip()] = len(lines) - 1

        loops_total = _safe_int(repeat_count, 1)
        iteration = 0
        try:
            while not self.stop_event.is_set():
                iteration += 1
                if loops_total > 0 and iteration > loops_total:
                    break
                self.set_status(f"Trạng thái: Đang chạy (Lượt {iteration})")
                retry_counts = {}
                idx = 0
                while idx < len(lines):
                    if self.stop_event.is_set():
                        break
                    while not self.pause_event.wait(timeout=0.1):
                        if self.stop_event.is_set():
                            break
                    if self.stop_event.is_set():
                        break

                    parts = re.findall(r'"[^"]*"|\S+', lines[idx])
                    if not parts:
                        idx += 1
                        continue
                    cmd = parts[0].upper()
                    if cmd in ("KET_THUC_LAP", "NHAN"):
                        idx += 1
                        continue
                    if cmd == "KET_THUC":
                        self.log(f"[Dòng {idx + 1}] Gặp lệnh KET_THUC.")
                        break

                    rest, policy = _extract_error_policy(parts[1:])
                    try:
                        self._execute_line(idx + 1, cmd, rest, speed)
                        retry_counts.pop(idx, None)
                        idx += 1
                    except Exception as exc:
                        self.log(f"[LỖI Dòng {idx + 1}] {exc}")
                        next_idx, should_stop = self._recover_from_error(idx + 1, idx, policy, retry_counts, labels, speed)
                        if should_stop:
                            self.stop_event.set()
                            break
                        idx = next_idx

            self.set_status("Trạng thái: Đã dừng" if self.stop_event.is_set() else "Trạng thái: Hoàn tất")
            self.log("Kịch bản đã dừng." if self.stop_event.is_set() else "Hoàn tất thực thi kịch bản.")
        except Exception as exc:
            self.set_status("Trạng thái: Lỗi thực thi")
            self.log(f"Lỗi tại kịch bản: {exc}")
        finally:
            self._release_modifiers()
            self.is_running = False
            self.on_finish()

    def _execute_line(self, line_no, cmd, rest, speed):
        if cmd == "CHO":
            ms = _safe_float(rest[0], 500.0) if rest else 500.0
            self.log(f"[Dòng {line_no}] Chờ {int(ms)} ms")
            self._wait_interruptible((ms / 1000.0) / speed)

        elif cmd == "CHUYEN_CUA_SO":
            raw_title = (rest[0] if rest else "").strip('"')
            target_title = self._interpolate(raw_title).strip()
            p = self._parse_kv(rest[1:])
            fallback_path = self._interpolate(p.get("duong_dan", "")).strip()
            wait_after_ms = max(0.0, _safe_float(p.get("cho_sau_ms", "250"), 250.0))

            ok, matched_title = activate_window_by_title(target_title)
            if ok:
                self.log(f"[Dòng {line_no}] Đã chuyển sang cửa sổ: {matched_title}")
            elif fallback_path:
                self._open_windows_target(fallback_path)
                self._wait_interruptible(1.0)
                activate_window_by_title(target_title)
            else:
                raise StepExecutionError(f"Không tìm thấy cửa sổ chứa: '{target_title}'")
            if wait_after_ms > 0:
                self._wait_interruptible((wait_after_ms / 1000.0) / speed)

        elif cmd == "DI_CHUYEN_CHUOT":
            p = self._parse_kv(rest)
            x = _safe_int(self._interpolate(p.get("x", "0")), 0)
            y = _safe_int(self._interpolate(p.get("y", "0")), 0)
            dur = _safe_float(p.get("thoi_gian_ms", "0"), 0.0) / 1000.0 / speed
            if pyautogui:
                pyautogui.moveTo(x, y, duration=dur)

        elif cmd == "NHAP_CHUOT":
            p = self._parse_kv(rest)
            button = {"trai": "left", "phai": "right", "giua": "middle"}.get(p.get("nut", "trai"), "left")
            kieu = p.get("kieu", "don")
            x = _safe_int(self._interpolate(p["x"]), 0) if "x" in p else None
            y = _safe_int(self._interpolate(p["y"]), 0) if "y" in p else None
            self.log(f"[Dòng {line_no}] Nhấp chuột ({button}, {kieu}) tại ({x}, {y})")
            if pyautogui:
                if x is not None and y is not None:
                    pyautogui.moveTo(x, y)
                if kieu == "dup":
                    pyautogui.doubleClick(button=button)
                else:
                    pyautogui.click(button=button)

        elif cmd in ("TIM_HINH_VA_CLICK", "TIM_HINH_MO_TAB"):
            p = self._parse_kv(rest)
            img_path = self._interpolate(p.get("mau_anh", ""))
            timeout_ms = _safe_int(p.get("toi_da_ms", "5000"), 5000)
            confidence = _safe_float(p.get("nguong_khop", "0.8"), 0.8)
            pos = self._find_image_on_screen(img_path, timeout_ms=timeout_ms, confidence=confidence)
            if not pos:
                raise StepExecutionError(f"Không thấy hình ảnh: {img_path}")
            if cmd == "TIM_HINH_VA_CLICK":
                button = {"trai": "left", "phai": "right", "giua": "middle"}.get(p.get("nut", "trai"), "left")
                kieu = p.get("kieu", "don")
                tx = _safe_int(self._interpolate(p["x_click"]), pos[0]) if "x_click" in p else pos[0]
                ty = _safe_int(self._interpolate(p["y_click"]), pos[1]) if "y_click" in p else pos[1]
                if pyautogui:
                    pyautogui.moveTo(tx, ty)
                    pyautogui.doubleClick(button=button) if kieu == "dup" else pyautogui.click(button=button)
            else:
                url = self._interpolate(p.get("url", "")).strip()
                if url:
                    if not re.match(r"^https?://", url, flags=re.IGNORECASE):
                        url = "https://" + url
                    webbrowser.open_new_tab(url)
                elif pyautogui:
                    pyautogui.hotkey("ctrl", "t")

        elif cmd == "GO_VAN_BAN":
            raw_txt = (rest[0] if rest else "").strip('"')
            text = self._interpolate(raw_txt).replace("\\n", "\n").replace("\\t", "\t")
            p = self._parse_kv(rest[1:])
            mode = p.get("che_do", "go_phim")
            repeat_n = max(1, _safe_int(p.get("lap", "1"), 1))
            wait_after_ms = max(0.0, _safe_float(p.get("cho_sau_ms", "0"), 0.0))
            interval = (_safe_float(p.get("do_tre_ms", "20"), 20.0) / 1000.0) / speed
            for _ in range(repeat_n):
                if self.stop_event.is_set():
                    break
                if mode == "dan_clipboard" and sys.platform.startswith("win"):
                    set_clipboard_unicode_win(text)
                    self._wait_interruptible(0.08)
                    if pyautogui:
                        pyautogui.hotkey("ctrl", "v")
                elif pyautogui:
                    pyautogui.write(text, interval=interval)
                if wait_after_ms > 0:
                    self._wait_interruptible((wait_after_ms / 1000.0) / speed)

        elif cmd == "NHAN_PHIM":
            key_name = (rest[0] if rest else "enter").strip('"').lower()
            p = self._parse_kv(rest[1:])
            repeat_n = max(1, _safe_int(p.get("lap", "1"), 1))
            wait_after_ms = max(0.0, _safe_float(p.get("cho_sau_ms", "0"), 0.0))
            for _ in range(repeat_n):
                if self.stop_event.is_set():
                    break
                if pyautogui:
                    pyautogui.press(key_name)
                if wait_after_ms > 0:
                    self._wait_interruptible((wait_after_ms / 1000.0) / speed)

        elif cmd == "TO_HOP_PHIM":
            combo = (rest[0] if rest else "").strip('"')
            p = self._parse_kv(rest[1:])
            repeat_n = max(1, _safe_int(p.get("lap", "1"), 1))
            wait_after_ms = max(0.0, _safe_float(p.get("cho_sau_ms", "0"), 0.0))
            for _ in range(repeat_n):
                if self.stop_event.is_set():
                    break
                self._press_combo_safe(combo, speed)
                if wait_after_ms > 0:
                    self._wait_interruptible((wait_after_ms / 1000.0) / speed)

        elif cmd in ("MO_THU_MUC", "MO_TEP"):
            target = self._interpolate((rest[0] if rest else "").strip('"'))
            self.log(f"[Dòng {line_no}] Mở: {target}")
            self._open_windows_target(target)

        elif cmd == "MO_TRANG_WEB":
            url = self._interpolate((rest[0] if rest else "").strip('"')).strip()
            if url and not re.match(r"^https?://", url, flags=re.IGNORECASE):
                url = "https://" + url
            self.log(f"[Dòng {line_no}] Mở web: {url}")
            webbrowser.open(url)

        elif cmd == "GAN_BIEN":
            p = self._parse_kv(rest)
            for k, v in p.items():
                self.variables[k] = self._interpolate(v)

        elif cmd == "GHI_LOG":
            msg = " ".join(rest).strip('"')
            self.log(f"[LOG Dòng {line_no}] {self._interpolate(msg)}")

        else:
            raise StepExecutionError(f"Chưa hỗ trợ lệnh: {cmd}")


class VietMacroApp:
    def __init__(self, root):
        self.root = root
        self.root.title("VietMacro Studio v4.8")
        self.root.geometry("980x660")
        self.root.configure(bg=COLORS["bg"])

        self.settings = load_settings()
        self.current_file = None
        self.recording = False
        self._mouse_listener = None
        self._hotkey_listener = None

        self.engine = MacroEngine(self.log, self.set_status, self._on_engine_finish)
        self._build_ui()
        self.editor.insert("1.0", DEFAULT_SCRIPT)
        self._bind_hotkeys()
        self._start_global_hotkeys()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        top = tk.Frame(self.root, bg=COLORS["toolbar"], padx=8, pady=6)
        top.pack(fill="x")

        self.btn_play = make_color_button(top, "Chạy", COLORS["home"], COLORS["home_hover"], self.run_script)
        self.btn_pause = make_color_button(top, "Tạm dừng", COLORS["pause"], COLORS["pause_hover"], self.engine.toggle_pause)
        self.btn_stop = make_color_button(top, "Dừng (F12)", COLORS["stop"], COLORS["stop_hover"], self.engine.stop)
        self.btn_rec = make_color_button(top, "Ghi chuột", COLORS["click"], COLORS["click_hover"], self.toggle_record)
        make_color_button(top, "Tọa độ (F9)", COLORS["win"], COLORS["win_hover"], self.insert_current_click)
        make_color_button(top, "Cửa sổ", COLORS["file"], COLORS["file_hover"], self.insert_window_dialog)
        make_color_button(top, "Ảnh mẫu", COLORS["img"], COLORS["img_hover"], self.capture_image_dialog)
        make_color_button(top, "Nếu lỗi...", COLORS["err"], COLORS["err_hover"], self.insert_error_policy)
        make_color_button(top, "Kiểm tra", COLORS["check"], COLORS["check_hover"], self.validate_script)
        make_color_button(top, "Cài đặt", COLORS["cfg"], COLORS["cfg_hover"], self.open_settings_dialog)

        for btn in top.winfo_children():
            btn.pack(side="left", padx=3)

        meta = tk.Frame(self.root, bg=COLORS["panel"], padx=10, pady=5)
        meta.pack(fill="x")
        tk.Label(meta, text="Lặp:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side="left")
        self.var_repeat = tk.StringVar(value=self.settings["repeat"])
        tk.Entry(meta, textvariable=self.var_repeat, width=6).pack(side="left", padx=(2, 10))
        tk.Label(meta, text="Tốc độ:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side="left")
        self.var_speed = tk.StringVar(value=self.settings["speed"])
        tk.Entry(meta, textvariable=self.var_speed, width=6).pack(side="left", padx=(2, 12))
        make_color_button(meta, "Mở", COLORS["cfg"], COLORS["cfg_hover"], self.open_file, padx=8, pady=2).pack(side="left", padx=2)
        make_color_button(meta, "Lưu", COLORS["home"], COLORS["home_hover"], self.save_file, padx=8, pady=2).pack(side="left", padx=2)
        self.lbl_status = tk.Label(meta, text="Trạng thái: Sẵn sàng", bg=COLORS["panel"], fg=COLORS["muted"], font=("Segoe UI", 9, "bold"))
        self.lbl_status.pack(side="right")

        pane = tk.PanedWindow(self.root, orient="vertical", sashrelief="raised", bg=COLORS["border"])
        pane.pack(fill="both", expand=True, padx=8, pady=6)

        self.editor = scrolledtext.ScrolledText(
            pane, height=22, bg=COLORS["editor_bg"], fg=COLORS["editor_fg"],
            insertbackground="#FFFFFF", font=("Consolas", 10), undo=True
        )
        pane.add(self.editor)

        self.log_box = scrolledtext.ScrolledText(
            pane, height=8, bg=COLORS["log_bg"], fg=COLORS["log_fg"],
            font=("Consolas", 9), state="disabled"
        )
        pane.add(self.log_box)

    def log(self, msg):
        def _append():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", f"[{time.strftime('%H:%M:%S')}] {msg}\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.root.after(0, _append)

    def set_status(self, text):
        self.root.after(0, lambda: self.lbl_status.configure(text=text))

    def _on_engine_finish(self):
        self.root.after(0, lambda: self.btn_play.configure(text="Chạy"))

    def run_script(self):
        if self.engine.is_running:
            return
        script = self.editor.get("1.0", "end")
        repeat_val = _safe_int(self.var_repeat.get(), 1)
        speed_val = max(0.1, _safe_float(self.var_speed.get(), 1.0))
        self.btn_play.configure(text="Đang chạy...")
        threading.Thread(target=self.engine.run_script, args=(script, repeat_val, speed_val), daemon=True).start()

    def insert_current_click(self):
        if not pyautogui:
            messagebox.showwarning("Thiếu thư viện", "Chưa cài pyautogui để lấy tọa độ chuột.")
            return
        x, y = pyautogui.position()
        self.editor.insert("insert", f'NHAP_CHUOT x={x} y={y} nut=trai kieu=don\n')
        self.log(f"Đã chèn tọa độ ({x}, {y}).")

    def toggle_record(self):
        if not mouse:
            messagebox.showwarning("Thiếu thư viện", "Chưa cài pynput để ghi chuột.")
            return
        if not self.recording:
            self.recording = True
            self.btn_rec.configure(text="Dừng ghi", bg=COLORS["stop"], hover_bg=COLORS["stop_hover"])
            self.log("Đang ghi click chuột (bấm 'Dừng ghi' để kết thúc)...")
            def on_click(x, y, button, pressed):
                if pressed and self.recording:
                    btn_name = "phai" if button == mouse.Button.right else ("giua" if button == mouse.Button.middle else "trai")
                    self.root.after(0, lambda: self.editor.insert("insert", f'NHAP_CHUOT x={int(x)} y={int(y)} nut={btn_name} kieu=don\n'))
            self._mouse_listener = mouse.Listener(on_click=on_click)
            self._mouse_listener.start()
        else:
            self.recording = False
            if self._mouse_listener:
                self._mouse_listener.stop()
                self._mouse_listener = None
            self.btn_rec.configure(text="Ghi chuột", bg=COLORS["click"], hover_bg=COLORS["click_hover"])
            self.log("Đã dừng ghi chuột.")

    def insert_window_dialog(self):
        wins = list_open_windows()
        dlg = tk.Toplevel(self.root)
        dlg.title("Chọn cửa sổ đang mở")
        dlg.geometry("420x260")
        lb = tk.Listbox(dlg)
        lb.pack(fill="both", expand=True, padx=8, pady=8)
        for w in wins:
            lb.insert("end", w)
        def pick():
            sel = lb.curselection()
            if sel:
                title = lb.get(sel[0]).replace('"', "")
                self.editor.insert("insert", f'CHUYEN_CUA_SO "{title}" cho_sau_ms=300\n')
                dlg.destroy()
        tk.Button(dlg, text="Chèn lệnh", command=pick).pack(pady=(0, 8))

    def capture_image_dialog(self):
        if not ImageGrab:
            messagebox.showwarning("Thiếu thư viện", "Chưa cài Pillow (ImageGrab).")
            return
        os.makedirs(CAPTURE_DIR, exist_ok=True)
        path = os.path.join(CAPTURE_DIR, f"mau_{int(time.time())}.png")
        self.root.iconify()
        self.root.after(600, lambda: self._finish_capture(path))

    def _finish_capture(self, path):
        try:
            img = ImageGrab.grab()
            img.save(path)
            self.editor.insert("insert", f'TIM_HINH_VA_CLICK mau_anh="{path}" toi_da_ms=5000 nguong_khop=0.8\n')
            self.log(f"Đã lưu ảnh mẫu: {path}")
        finally:
            self.root.deiconify()

    def insert_error_policy(self):
        self.editor.insert("insert", ' loi=nhay nhan=BUOC_1 thu_lai=2 cho_thu_lai_ms=800\n')

    def validate_script(self):
        labels, refs, errors = set(), [], []
        lines = self.editor.get("1.0", "end").splitlines()
        for i, ln in enumerate(lines, 1):
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            norm = self.engine._normalize_line(s)
            parts = re.findall(r'"[^"]*"|\S+', norm)
            cmd = parts[0].upper()
            if cmd not in KNOWN_COMMANDS:
                errors.append(f"Dòng {i}: Lệnh lạ '{cmd}'")
            if cmd == "NHAN" and len(parts) >= 2:
                labels.add(parts[1].strip())
            m_lbl = re.search(r"\bnhan=(\S+)", norm)
            if m_lbl:
                refs.append((i, m_lbl.group(1).strip('"')))
            m_img = re.search(r'mau_anh="([^"]+)"', norm)
            if m_img and not os.path.exists(m_img.group(1)):
                errors.append(f"Dòng {i}: Không tìm thấy ảnh '{m_img.group(1)}'")
        for line_no, lbl in refs:
            if lbl not in labels:
                errors.append(f"Dòng {line_no}: Thiếu nhãn NHAN {lbl}")
        if errors:
            messagebox.showwarning("Kết quả kiểm tra", "\n".join(errors))
        else:
            messagebox.showinfo("Kết quả kiểm tra", "Kịch bản hợp lệ, không phát hiện lỗi.")

    def open_settings_dialog(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("Cài đặt")
        dlg.geometry("320x180")
        hk = self.settings["hotkeys"]
        entries = {}
        for row, key in enumerate(("click", "stop")):
            tk.Label(dlg, text=f"Phím {key}:").grid(row=row, column=0, padx=10, pady=8, sticky="w")
            ent = tk.Entry(dlg)
            ent.insert(0, hk.get(key, ""))
            ent.grid(row=row, column=1, padx=10, pady=8)
            entries[key] = ent

        def save_dlg():
            for k, ent in entries.items():
                val = ent.get().strip()
                if val:
                    hk[k] = val
            self.settings["repeat"] = self.var_repeat.get().strip() or "1"
            self.settings["speed"] = self.var_speed.get().strip() or "1.0"
            save_settings(self.settings)
            self._bind_hotkeys()
            self._start_global_hotkeys()
            dlg.destroy()

        tk.Button(dlg, text="Lưu", command=save_dlg).grid(row=2, column=0, columnspan=2, pady=12)

    def open_file(self):
        path = filedialog.askopenfilename(filetypes=[("Kịch bản VietMacro", "*.vm *.txt"), ("Tất cả", "*.*")])
        if path:
            with open(path, "r", encoding="utf-8") as f:
                self.editor.delete("1.0", "end")
                self.editor.insert("1.0", f.read())
            self.current_file = path
            self.log(f"Đã mở: {path}")

    def save_file(self):
        path = self.current_file or filedialog.asksaveasfilename(defaultextension=".vm", filetypes=[("Kịch bản VietMacro", "*.vm"), ("Text", "*.txt")])
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.editor.get("1.0", "end"))
            self.current_file = path
            self.log(f"Đã lưu: {path}")

    def _bind_hotkeys(self):
        hk = self.settings["hotkeys"]
        actions = {
            "new": lambda _e=None: self.editor.delete("1.0", "end"),
            "open": lambda _e=None: self.open_file(),
            "save": lambda _e=None: self.save_file(),
            "record": lambda _e=None: self.toggle_record(),
            "play": lambda _e=None: self.run_script(),
            "click": lambda _e=None: self.insert_current_click(),
            "stop": lambda _e=None: self.engine.stop(),
        }
        for name, fn in actions.items():
            seq = hotkey_to_tk_sequence(hk.get(name, ""))
            if seq:
                try:
                    self.root.bind_all(seq, fn)
                except Exception:
                    pass

    def _start_global_hotkeys(self):
        if self._hotkey_listener:
            try:
                self._hotkey_listener.stop()
            except Exception:
                pass
            self._hotkey_listener = None
        if not keyboard:
            return
        stop_key = hotkey_to_pynput_key(self.settings["hotkeys"].get("stop", "F12"))
        click_key = hotkey_to_pynput_key(self.settings["hotkeys"].get("click", "F9"))

        def on_press(key):
            if stop_key and key == stop_key:
                self.engine.stop()
            elif click_key and key == click_key:
                self.root.after(0, self.insert_current_click)

        self._hotkey_listener = keyboard.Listener(on_press=on_press)
        self._hotkey_listener.start()

    def _on_close(self):
        self.engine.stop()
        if self._mouse_listener:
            self._mouse_listener.stop()
        if self._hotkey_listener:
            self._hotkey_listener.stop()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = VietMacroApp(root)
    root.mainloop()
