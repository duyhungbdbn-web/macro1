import os
import re
import sys
import json
import time
import threading
import webbrowser
import tkinter as tk
import tkinter.font as tkfont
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
    from PIL import ImageGrab
except Exception:
    ImageGrab = None

try:
    from pynput import mouse, keyboard
except Exception:
    mouse = None
    keyboard = None


DEFAULT_SCRIPT = """# Kịch bản mẫu VietMacro Studio cho Windows (v4.8)
# - Nhấn F12 (hoặc phím dừng trong Cài đặt) ở BẤT KỲ CỬA SỔ/TAB NÀO để dừng khẩn cấp.
# - Dùng "Nếu lỗi thì..." để đặt nhãn lặp lại, đóng popup hoặc mở lại cửa sổ khi lệch bước.
# - Dùng "Kiểm tra" để rà lỗi thiếu NHAN, sai tọa độ hoặc mất ảnh mẫu trước khi chạy.

NHAN BUOC_1
CHUYEN_CUA_SO "DuLieu" cho_sau_ms=400 loi=mo_lai cua_so="DuLieu" nhan=BUOC_1 thu_lai=2
# Ví dụ khi không thấy ảnh bước tiếp theo -> thử đóng popup rồi lặp lại từ BUOC_1:
# TIM_HINH_VA_CLICK mau_anh="nut.png" loi=dong_popup nhan=BUOC_1 thu_lai=2 cho_thu_lai_ms=800
GHI_LOG "San sang chay kich ban v4.8."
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
    "editor_bg": "#0F172A",
    "editor_fg": "#E2E8F0",
    "log_bg": "#1E293B",
    "log_fg": "#94A3B8",
}


class StepExecutionError(RuntimeError):
    pass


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
    """Nút bấm bo góc vẽ bằng Canvas, hỗ trợ hover và hiệu ứng nhấn."""

    def __init__(
        self,
        parent,
        text,
        bg,
        hover_bg,
        command,
        fg="#FFFFFF",
        radius=9,
        padx=11,
        pady=5,
        font=("Segoe UI", 9, "bold"),
    ):
        self._bg = bg
        self._hover_bg = hover_bg
        self._press_bg = hover_bg
        self._fg = fg
        self._radius = radius
        self._command = command
        self._font = tkfont.Font(font=font)
        self._text = text

        parent_bg = COLORS["toolbar"]
        try:
            parent_bg = parent.cget("bg")
        except Exception:
            pass

        text_w = self._font.measure(text)
        text_h = self._font.metrics("linespace")
        w = max(radius * 2 + 12, text_w + padx * 2)
        h = max(radius * 2 + 8, text_h + pady * 2)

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

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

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
        self.create_text(
            w / 2,
            h / 2 + offset_y,
            text=self._text,
            fill=self._fg,
            font=self._font,
        )

    def configure(self, cnf=None, **kw):
        text_changed = False
        if "text" in kw:
            self._text = kw.pop("text")
            text_changed = True
        if "bg" in kw:
            self._bg = kw.pop("bg")
            text_changed = True
        if "hover_bg" in kw:
            self._hover_bg = kw.pop("hover_bg")
            text_changed = True
        super().configure(cnf, **kw)
        if text_changed:
            text_w = self._font.measure(self._text)
            text_h = self._font.metrics("linespace")
            w = max(self._radius * 2 + 12, text_w + 22)
            h = max(self._radius * 2 + 8, text_h + 10)
            super().configure(width=w, height=h)
            self._draw(self._bg)

    config = configure

    def _on_enter(self, _e):
        self._draw(self._hover_bg)

    def _on_leave(self, _e):
        self._draw(self._bg)

    def _on_press(self, _e):
        self._draw(self._press_bg, offset_y=1)

    def _on_release(self, e):
        w = int(self["width"])
        h = int(self["height"])
        inside = 0 <= e.x <= w and 0 <= e.y <= h
        self._draw(self._hover_bg if inside else self._bg)
        if inside and callable(self._command):
            self._command()


def make_color_button(parent, text, bg, hover_bg, command, fg="#FFFFFF", padx=11, pady=5, font=("Segoe UI", 9, "bold"), radius=9):
    return RoundedButton(
        parent,
        text=text,
        bg=bg,
        hover_bg=hover_bg,
        command=command,
        fg=fg,
        radius=radius,
        padx=padx,
        pady=pady,
        font=font,
    )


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

    def enum_cb(hwnd, lparam):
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

    def enum_cb(hwnd, lparam):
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
    user32.SetForegroundWindow(hwnd)
    user32.keybd_event(0x12, 0, 2, 0)
    return True, found["title"]


def _extract_error_policy(rest):
    """
    Hỗ trợ các tham số ở cuối dòng:
    - loi=dung|bo_qua|nhay|dong_popup|mo_lai
    - nhan=TEN_NHAN (điểm quay lại vòng lặp)
    - thu_lai=2 (số lần phục hồi tối đa, 0 = vô hạn)
    - cho_thu_lai_ms=800
    - cua_so="Tên cửa sổ" (dùng cho loi=mo_lai)
    - duong_dan="Đường dẫn" (dùng cho loi=mo_lai)
    - sau_loi=lap_lai|nhay|dung (dùng cho dong_popup / mo_lai)
    """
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
                policy[k] = max(0, int(float(v)))
            elif k == "cho_thu_lai_ms":
                policy[k] = max(0.0, float(v))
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
                if v.startswith('"') and v.endswith('"') and len(v) >= 2:
                    v = v[1:-1]
                params[k.strip()] = v
        return params

    def _normalize_line(self, line):
    def _clean_target(match):
        val = match.group(1).strip().strip('"').strip("'")
        return val

    m_folder = re.match(r"^(?:mở thư mục|mo thu muc|mở folder|mo folder)\s*:\s*(.+)$", line, flags=re.IGNORECASE)
    if m_folder:
        return 'MO_THU_MUC "' + _clean_target(m_folder) + '"'
    m_file = re.match(r"^(?:mở tệp|mo tep|mở file|mo file|mở ứng dụng|mo ung dung)\s*:\s*(.+)$", line, flags=re.IGNORECASE)
    if m_file:
        return 'MO_TEP "' + _clean_target(m_file) + '"'
    m_win = re.match(r"^(?:chuyển cửa sổ|chuyen cua so|chọn cửa sổ|chon cua so)\s*:\s*(.+)$", line, flags=re.IGNORECASE)
    if m_win:
        return 'CHUYEN_CUA_SO "' + _clean_target(m_win) + '"'
    m_web = re.match(r"^(?:mở web|mở trang web|mo web|mo trang web)\s*:\s*(.+)$", line, flags=re.IGNORECASE)
    if m_web:
        return 'MO_TRANG_WEB "' + _clean_target(m_web) + '"'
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
            return "đích", clean_path
        webbrowser.open(clean_path)
        return "đường dẫn", clean_path

    def _find_image_on_screen(self, img_path, timeout_ms=5000, confidence=0.8):
        if not pyautogui:
            self.log("[CẢNH BÁO] Chưa cài thư viện pyautogui.")
            return None
        if not os.path.exists(img_path):
            raise StepExecutionError(f"Không tìm thấy tệp ảnh mẫu: {img_path}")

        deadline = time.time() + max(0.2, float(timeout_ms) / 1000.0)
        use_conf = True
        while time.time() <= deadline:
            if self.stop_event.is_set():
                return None
            self.pause_event.wait(timeout=0.05)
            try:
                loc = pyautogui.locateCenterOnScreen(img_path, confidence=float(confidence)) if use_conf else pyautogui.locateCenterOnScreen(img_path)
                if loc is not None:
                    return (int(loc.x), int(loc.y))
            except TypeError:
                use_conf = False
                self.log("[LƯU Ý] Chưa có opencv-python, chuyển sang khớp ảnh chính xác.")
            except Exception:
                pass
            self._wait_interruptible(0.25)
        return None

    def _set_clipboard_win(self, text):
        import subprocess
        escaped = text.replace("'", "''")
        subprocess.run(["powershell", "-NoProfile", "-Command", f"Set-Clipboard -Value '{escaped}'"], check=False)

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

        if mode == "dong_popup":
            used = retry_counts.get(idx, 0)
            max_retry = policy["thu_lai"]
            if max_retry > 0 and used >= max_retry:
                self.log(f"[Phục hồi] Đã thử đóng popup {max_retry} lần nhưng vẫn lỗi. Dừng kịch bản.")
                return idx, True
            retry_counts[idx] = used + 1
            self.log(f"[Phục hồi] Thử đóng thông báo lỗi (Esc) lần {retry_counts[idx]}/{max_retry if max_retry > 0 else '∞'}...")
            if pyautogui:
                pyautogui.press("escape")
            self._wait_interruptible((policy["cho_thu_lai_ms"] / 1000.0) / speed)
            if policy["sau_loi"] == "dung":
                return idx, True
            if policy["nhan"] in labels:
                return labels[policy["nhan"]], False
            return idx, False

        if mode == "mo_lai":
            used = retry_counts.get(idx, 0)
            max_retry = policy["thu_lai"]
            if max_retry > 0 and used >= max_retry:
                self.log(f"[Phục hồi] Đã mở lại {max_retry} lần nhưng vẫn lỗi. Dừng kịch bản.")
                return idx, True
            retry_counts[idx] = used + 1
            win_title = self._interpolate(policy["cua_so"]).strip()
            target_path = self._interpolate(policy["duong_dan"]).strip()
            self.log(f"[Phục hồi] Đang đưa cửa sổ/ứng dụng về đúng vị trí (lần {retry_counts[idx]})...")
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

        if mode == "nhay" and policy["nhan"] in labels:
            used = retry_counts.get(idx, 0)
            max_retry = policy["thu_lai"]
            if max_retry == 0 or used < max_retry:
                retry_counts[idx] = used + 1
                target_lbl = policy["nhan"]
                self.log(
                    f"[Phục hồi] Quay lại lặp từ nhãn '{target_lbl}' "
                    f"(lần {retry_counts[idx]}/{max_retry if max_retry > 0 else '∞'})..."
                )
                self._wait_interruptible((policy["cho_thu_lai_ms"] / 1000.0) / speed)
                return labels[target_lbl], False
            self.log(f"[Phục hồi] Đã vượt quá {max_retry} lần lặp lại. Dừng kịch bản.")
            return idx, True

        self.log("[Phục hồi] Dừng kịch bản ngay.")
        return idx, True

    def run_script(self, script_text, repeat_count=1, speed=1.0):
        self.stop_event.clear()
        self.pause_event.set()
        self.is_running = True
        self.variables = {}
        speed = max(0.1, float(speed))

        lines = []
        labels = {}
        for ln in script_text.splitlines():
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            norm = self._normalize_line(s)
            lines.append(norm)
            parts = re.findall(r'"[^"]*"|\S+', norm)
            if parts and parts[0].upper() == "NHAN" and len(parts) >= 2:
                labels[parts[1].strip()] = len(lines) - 1

        try:
            loops_total = int(repeat_count)
        except ValueError:
            loops_total = 1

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
                    self.pause_event.wait()
                    if self.stop_event.is_set():
                        break

                    line = lines[idx]
                    line_no = idx + 1
                    parts = re.findall(r'"[^"]*"|\S+', line)
                    if not parts:
                        idx += 1
                        continue
                    cmd = parts[0].upper()

                    if cmd in ("KET_THUC_LAP", "NHAN"):
                        idx += 1
                        continue
                    if cmd == "KET_THUC":
                        self.log(f"[Dòng {line_no}] Gặp lệnh KET_THUC.")
                        break

                    rest, policy = _extract_error_policy(parts[1:])
                    try:
                        self._execute_line(line_no, cmd, rest, speed)
                        retry_counts.pop(idx, None)
                        idx += 1
                    except Exception as exc:
                        self.log(f"[LỖI Dòng {line_no}] {exc}")
                        next_idx, should_stop = self._recover_from_error(line_no, idx, policy, retry_counts, labels, speed)
                        if should_stop:
                            self.stop_event.set()
                            break
                        idx = next_idx

            if self.stop_event.is_set():
                self.set_status("Trạng thái: Đã dừng")
                self.log("Kịch bản đã dừng.")
            else:
                self.set_status("Trạng thái: Hoàn tất")
                self.log("Hoàn tất thực thi kịch bản.")
        except Exception as exc:
            self.set_status("Trạng thái: Lỗi thực thi")
            self.log(f"Lỗi tại kịch bản: {exc}")
        finally:
            self._release_modifiers()
            self.is_running = False
            self.on_finish()

    def _execute_line(self, line_no, cmd, rest, speed):
        if cmd == "CHO":
            ms = float(rest[0]) if rest else 500
            self.log(f"[Dòng {line_no}] Chờ {int(ms)} ms")
            self._wait_interruptible((ms / 1000.0) / speed)

        elif cmd == "CHUYEN_CUA_SO":
            raw_title = rest[0] if rest else ""
            if raw_title.startswith('"') and raw_title.endswith('"') and len(raw_title) >= 2:
                raw_title = raw_title[1:-1]
            target_title = self._interpolate(raw_title).strip()
            p = self._parse_kv(rest[1:])
            fallback_path = self._interpolate(p.get("duong_dan", "")).strip()
            wait_after_ms = max(0.0, float(p.get("cho_sau_ms", "250")))

            ok, matched_title = activate_window_by_title(target_title)
            if ok:
                self.log(f"[Dòng {line_no}] Đã chuyển sang cửa sổ đang mở: {matched_title}")
            elif fallback_path:
                self.log(f"[Dòng {line_no}] Chưa thấy cửa sổ '{target_title}', đang mở: {fallback_path}")
                self._open_windows_target(fallback_path)
                self._wait_interruptible(1.0)
                activate_window_by_title(target_title)
            else:
                raise StepExecutionError(f"Không tìm thấy cửa sổ đang mở chứa: '{target_title}'")

            if wait_after_ms > 0:
                self._wait_interruptible((wait_after_ms / 1000.0) / speed)

        elif cmd == "DI_CHUYEN_CHUOT":
            p = self._parse_kv(rest)
            x = int(float(self._interpolate(p.get("x", "0"))))
            y = int(float(self._interpolate(p.get("y", "0"))))
            dur = float(p.get("thoi_gian_ms", "0")) / 1000.0 / speed
            if pyautogui:
                pyautogui.moveTo(x, y, duration=dur)

        elif cmd == "NHAP_CHUOT":
            p = self._parse_kv(rest)
            btn_map = {"trai": "left", "phai": "right", "giua": "middle"}
            button = btn_map.get(p.get("nut", "trai"), "left")
            kieu = p.get("kieu", "don")
            x = int(float(self._interpolate(p["x"]))) if "x" in p else None
            y = int(float(self._interpolate(p["y"]))) if "y" in p else None
            self.log(f"[Dòng {line_no}] Nhấp chuột ({button}, {kieu}) tại ({x}, {y})")
            if pyautogui:
                if x is not None and y is not None:
                    pyautogui.moveTo(x, y)
                if kieu == "dup":
                    pyautogui.doubleClick(button=button)
                else:
                    pyautogui.click(button=button)

        elif cmd == "TIM_HINH_VA_CLICK":
            p = self._parse_kv(rest)
            img_path = self._interpolate(p.get("mau_anh", ""))
            timeout_ms = int(float(p.get("toi_da_ms", "5000")))
            confidence = float(p.get("nguong_khop", "0.8"))
            btn_map = {"trai": "left", "phai": "right", "giua": "middle"}
            button = btn_map.get(p.get("nut", "trai"), "left")
            kieu = p.get("kieu", "don")
            self.log(f"[Dòng {line_no}] Đang tìm hình: {img_path}...")
            pos = self._find_image_on_screen(img_path, timeout_ms=timeout_ms, confidence=confidence)
            if pos:
                tx = int(float(self._interpolate(p["x_click"]))) if "x_click" in p else pos[0]
                ty = int(float(self._interpolate(p["y_click"]))) if "y_click" in p else pos[1]
                self.log(f"[Dòng {line_no}] ĐÃ THẤY hình tại {pos} -> Click ({tx}, {ty})")
                if pyautogui:
                    pyautogui.moveTo(tx, ty)
                    if kieu == "dup":
                        pyautogui.doubleClick(button=button)
                    else:
                        pyautogui.click(button=button)
            else:
                raise StepExecutionError(f"Không thấy hình ảnh trên màn hình: {img_path}")

        elif cmd == "TIM_HINH_MO_TAB":
            p = self._parse_kv(rest)
            img_path = self._interpolate(p.get("mau_anh", ""))
            url = self._interpolate(p.get("url", "")).strip()
            timeout_ms = int(float(p.get("toi_da_ms", "5000")))
            confidence = float(p.get("nguong_khop", "0.8"))
            pos = self._find_image_on_screen(img_path, timeout_ms=timeout_ms, confidence=confidence)
            if pos:
                if url:
                    if not re.match(r"^https?://", url, flags=re.IGNORECASE):
                        url = "https://" + url
                    webbrowser.open_new_tab(url)
                elif pyautogui:
                    pyautogui.hotkey("ctrl", "t")
            else:
                raise StepExecutionError(f"Không thấy hình ảnh trên màn hình: {img_path}")

        elif cmd == "GO_VAN_BAN":
            raw_txt = rest[0] if rest else '""'
            if raw_txt.startswith('"') and raw_txt.endswith('"') and len(raw_txt) >= 2:
                raw_txt = raw_txt[1:-1]
            text = self._interpolate(raw_txt).replace("\\n", "\n").replace("\\t", "\t")
            p = self._parse_kv(rest[1:])
            mode = p.get("che_do", "go_phim")
            repeat_n = max(1, int(float(p.get("lap", "1"))))
            wait_after_ms = max(0.0, float(p.get("cho_sau_ms", "0")))
            interval = (float(p.get("do_tre_ms", "20")) / 1000.0) / speed
            for _ in range(repeat_n):
                if self.stop_event.is_set():
                    break
                if mode == "dan_clipboard" and sys.platform.startswith("win"):
                    self._set_clipboard_win(text)
                    self._wait_interruptible(0.08)
                    if pyautogui:
                        pyautogui.hotkey("ctrl", "v")
                elif pyautogui:
                    pyautogui.write(text, interval=interval)
                if wait_after_ms > 0:
                    self._wait_interruptible((wait_after_ms / 1000.0) / speed)

        elif cmd == "NHAN_PHIM":
            key_name = (rest[0] if rest else "enter").lower()
            p = self._parse_kv(rest[1:])
            repeat_n = max(1, int(float(p.get("lap", "1"))))
            wait_after_ms = max(0.0, float(p.get("cho_sau_ms", "0")))
            for _ in range(repeat_n):
                if self.stop_event.is_set():
                    break
                if pyautogui:
                    pyautogui.press(key_name)
                if wait_after_ms > 0:
                    self._wait_interruptible((wait_after_ms / 1000.0) / speed)

        elif cmd == "TO_HOP_PHIM":
            combo_raw = rest[0] if rest else ""
            if combo_raw.startswith('"') and combo_raw.endswith('"') and len(combo_raw) >= 2:
                combo_raw = combo_raw[1:-1]
            p = self._parse_kv(rest[1:])
            repeat_n = max(1, int(float(p.get("lap", "1"))))
            wait_after_ms = max(0.0, float(p.get("cho_sau_ms", "0")))
            for _ in range(repeat_n):
                if self.stop_event.is_set():
                    break
                self._press_combo_safe(combo_raw, speed)
                if wait_after_ms > 0:
                    self._wait_interruptible((wait_after_ms / 1000.0) / speed)

        elif cmd in ("MO_THU_MUC", "MO_TEP", "MO_FILE", "MO_UNG_DUNG"):
            target = rest[0] if rest else ""
            if target.startswith('"') and target.endswith('"') and len(target) >= 2:
                target = target[1:-1]
            target = self._interpolate(target).strip()
            kind, norm_target = self._open_windows_target(target)
            self.log(f"[Dòng {line_no}] Mở {kind}: {norm_target}")

        elif cmd == "MO_TRANG_WEB":
            url = rest[0] if rest else ""
            if url.startswith('"') and url.endswith('"') and len(url) >= 2:
                url = url[1:-1]
            url = self._interpolate(url).strip()
            if url and not re.match(r"^https?://", url, flags=re.IGNORECASE):
                url = "https://" + url
            webbrowser.open(url)

        elif cmd == "GAN":
            expr = " ".join(rest)
            if "=" in expr:
                var_name, val_expr = expr.split("=", 1)
                var_name = var_name.strip()
                val_expr = self._interpolate(val_expr.strip())
                if val_expr.startswith('"') and val_expr.endswith('"') and len(val_expr) >= 2:
                    self.variables[var_name] = val_expr[1:-1]
                else:
                    try:
                        self.variables[var_name] = eval(val_expr, {"__builtins__": {}}, self.variables)
                    except Exception:
                        self.variables[var_name] = val_expr

        elif cmd == "GHI_LOG":
            msg = rest[0] if rest
