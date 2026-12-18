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
    from PIL import ImageGrab, ImageTk
except Exception:
    ImageGrab = None
    ImageTk = None

try:
    from pynput import mouse, keyboard
except Exception:
    mouse = None
    keyboard = None


DEFAULT_SCRIPT = """# Kịch bản mẫu VietMacro Studio cho Windows (v4.8)
# - Nhấn F12 (hoặc phím dừng trong Cài đặt) ở BẤT KỲ CỬA SỔ/TAB NÀO để dừng khẩn cấp.
# - Bấm "Tìm hình ảnh" -> "Chụp vùng ảnh" để khoanh vùng trực tiếp trên màn hình.
#   (Trong lớp phủ chụp ảnh: kéo chuột chọn vùng, chuột phải hoặc Esc để hủy).
# - Bấm "Kiểm tra" để rà thiếu NHAN hoặc mất ảnh mẫu trước khi chạy.

NHAN BUOC_1
CHUYEN_CUA_SO "DuLieu" cho_sau_ms=400 loi=mo_lai cua_so="DuLieu" nhan=BUOC_1 thu_lai=2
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

KNOWN_COMMANDS = {
    "NHAN", "KET_THUC", "KET_THUC_LAP", "CHO", "CHUYEN_CUA_SO",
    "DI_CHUYEN_CHUOT", "NHAP_CHUOT", "TIM_HINH_VA_CLICK", "TIM_HINH_MO_TAB",
    "GO_VAN_BAN", "NHAN_PHIM", "TO_HOP_PHIM", "MO_THU_MUC", "MO_TEP",
    "MO_FILE", "MO_UNG_DUNG", "MO_TRANG_WEB", "GAN", "GHI_LOG",
}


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
        rules = [
            (r"^(?:mở thư mục|mo thu muc|mở folder|mo folder)\s*:\s*(.+)$", "MO_THU_MUC"),
            (r"^(?:mở tệp|mo tep|mở file|mo file|mở ứng dụng|mo ung dung)\s*:\s*(.+)$", "MO_TEP"),
            (r"^(?:chuyển cửa sổ|chuyen cua so|chọn cửa sổ|chon cua so)\s*:\s*(.+)$", "CHUYEN_CUA_SO"),
            (r"^(?:mở web|mở trang web|mo web|mo trang web)\s*:\s*(.+)$", "MO_TRANG_WEB"),
        ]
        for pat, cmd in rules:
            m = re.match(pat, line, flags=re.IGNORECASE)
            if m:
                target = m.group(1).strip().strip('"').strip("'")
                return f'{cmd} "{target}"'
        m_wait = re.match(r"^(?:chờ|cho)\s+(\d+(?:\.\d+)?)\s*(?:ms)?$", line, flags=re.IGNORECASE)
        if m_wait:
            return f"CHO {m_wait.group(1)}"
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
                self.log("[LƯU Ý] Chưa có opencv-python, chuyển sang tìm ảnh khớp chính xác.")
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
            self.log(f"[Xử lý lỗi] Bỏ qua dòng {line_no} và chạy tiếp.")
            return idx + 1, False

        if mode in ("dong_popup", "mo_lai", "nhay"):
            used = retry_counts.get(idx, 0)
            max_retry = policy["thu_lai"]
            if max_retry > 0 and used >= max_retry:
                self.log(f"[Xử lý lỗi] Đã vượt quá {max_retry} lần thử lại. Dừng kịch bản.")
                return idx, True
            retry_counts[idx] = used + 1

            if mode == "dong_popup":
                self.log(f"[Xử lý lỗi] Thử đóng popup (Esc) lần {retry_counts[idx]}...")
                if pyautogui:
                    pyautogui.press("escape")
            elif mode == "mo_lai":
                win_title = self._interpolate(policy["cua_so"]).strip()
                target_path = self._interpolate(policy["duong_dan"]).strip()
                if win_title:
                    ok, matched = activate_window_by_title(win_title)
                    if ok:
                        self.log(f"[Xử lý lỗi] Đã chuyển về cửa sổ: {matched}")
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

        self.log("[Xử lý lỗi] Dừng kịch bản ngay.")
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
            target_title = self._interpolate((rest[0] if rest else "").strip('"')).strip()
            p = self._parse_kv(rest[1:])
            fallback_path = self._interpolate(p.get("duong_dan", "")).strip()
            wait_after_ms = max(0.0, _safe_float(p.get("cho_sau_ms", "250"), 250.0))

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
                pyautogui.doubleClick(button=button) if kieu == "dup" else pyautogui.click(button=button)

        elif cmd in ("TIM_HINH_VA_CLICK", "TIM_HINH_MO_TAB"):
            p = self._parse_kv(rest)
            img_path = self._interpolate(p.get("mau_anh", ""))
            timeout_ms = _safe_int(p.get("toi_da_ms", "5000"), 5000)
            confidence = _safe_float(p.get("nguong_khop", "0.8"), 0.8)
            pos = self._find_image_on_screen(img_path, timeout_ms=timeout_ms, confidence=confidence)
            if not pos:
                raise StepExecutionError(f"Không thấy hình ảnh trên màn hình: {img_path}")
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
            text = self._interpolate((rest[0] if rest else "").strip('"')).replace("\\n", "\n").replace("\\t", "\t")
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

        elif cmd in ("MO_THU_MUC", "MO_TEP", "MO_FILE", "MO_UNG_DUNG"):
            target = self._interpolate((rest[0] if rest else "").strip('"')).strip()
            kind, norm_target = self._open_windows_target(target)
            self.log(f"[Dòng {line_no}] Mở {kind}: {norm_target}")

        elif cmd == "MO_TRANG_WEB":
            url = self._interpolate((rest[0] if rest else "").strip('"')).strip()
            if url and not re.match(r"^https?://", url, flags=re.IGNORECASE):
                url = "https://" + url
            self.log(f"[Dòng {line_no}] Mở trang web: {url}")
            webbrowser.open(url)

        elif cmd == "GAN":
            expr = " ".join(rest)
            if "=" in expr:
                var_name, val_expr = expr.split("=", 1)
                var_name = var_name.strip()
                val_expr = self._interpolate(val_expr.strip())
                if len(val_expr) >= 2 and val_expr.startswith('"') and val_expr.endswith('"'):
                    self.variables[var_name] = val_expr[1:-1]
                else:
                    try:
                        self.variables[var_name] = eval(val_expr, {"__builtins__": {}}, self.variables)
                    except Exception:
                        self.variables[var_name] = val_expr
                self.log(f"[Dòng {line_no}] Gán biến {var_name} = {self.variables[var_name]}")

        elif cmd == "GHI_LOG":
            msg = self._interpolate((rest[0] if rest else "").strip('"'))
            self.log(f"[LOG] {msg}")

        else:
            self.log(f"[Dòng {line_no}] Bỏ qua/chưa hỗ trợ lệnh: {cmd}")


class VietMacroWindowsApp:
    def __init__(self, root):
        self.root = root
        self.root.title("VietMacro Studio v4.8 - Tự Động Hóa Windows")
        self.root.geometry("1200x720")
        self.root.configure(bg=COLORS["bg"])
        self.settings = load_settings()
        self.current_file = None
        self.recording = False
        self.recorded_lines = []
        self._rec_lock = threading.Lock()
        self._mouse_listener = None
        self._key_listener = None
        self._global_stop_listener = None
        self._bound_sequences = []

        self.engine = MacroEngine(
            log_callback=self.append_log,
            status_callback=self.set_status,
            on_finish_callback=self._on_run_finished,
        )

        self._setup_styles()
        self._build_ui()
        self._apply_bindings_and_listener()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.editor.insert("1.0", DEFAULT_SCRIPT)

    def _setup_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TFrame", background=COLORS["bg"])
        style.configure("TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=("Segoe UI", 9))
        style.configure("TLabelframe", background=COLORS["panel"], bordercolor=COLORS["border"])
        style.configure("TLabelframe.Label", background=COLORS["panel"], foreground=COLORS["text"], font=("Segoe UI", 9, "bold"))

    def _stop_global_listener(self):
        if self._global_stop_listener:
            try:
                self._global_stop_listener.stop()
            except Exception:
                pass
            self._global_stop_listener = None

    def _apply_bindings_and_listener(self):
        for seq in self._bound_sequences:
            try:
                self.root.unbind(seq)
            except Exception:
                pass
        self._bound_sequences.clear()
        self._stop_global_listener()

        hk = self.settings["hotkeys"]
        actions = {
            "new": self.new_file,
            "open": self.open_file,
            "save": self.save_file,
            "record": self.toggle_record,
            "play": self.play_script,
            "click": self.open_click_builder_dialog,
            "stop": self.stop_script,
        }
        for key, fn in actions.items():
            seq = hotkey_to_tk_sequence(hk.get(key, ""))
            if seq:
                self.root.bind(seq, lambda _e, cb=fn: cb())
                self._bound_sequences.append(seq)

        if hasattr(self, "home_menu"):
            self.home_menu.entryconfigure(self._idx_new, label=f"Mới ({hk['new']})")
            self.home_menu.entryconfigure(self._idx_open, label=f"Mở ({hk['open']})")
            self.home_menu.entryconfigure(self._idx_save, label=f"Lưu ({hk['save']})")
            rec_lbl = "Dừng ghi" if self.recording else "Ghi thao tác"
            self.home_menu.entryconfigure(self._idx_rec, label=f"{rec_lbl} ({hk['record']})")
            self.home_menu.entryconfigure(self._idx_play, label=f"Phát kịch bản ({hk['play']})")
            self.home_menu.entryconfigure(self._idx_stop, label=f"Dừng ({hk['stop']})")

        if hasattr(self, "btn_click"):
            self.btn_click.configure(text=f"Nhấp chuột ({hk['click']})")

        stop_key = hotkey_to_pynput_key(hk.get("stop", "F12"))
        if keyboard and stop_key:
            def _on_global_press(key):
                if key == stop_key:
                    self.root.after(0, self.stop_script)
            try:
                listener = keyboard.Listener(on_press=_on_global_press)
                listener.daemon = True
                listener.start()
                self._global_stop_listener = listener
            except Exception as exc:
                self.append_log(f"[LƯU Ý] Không bật được phím dừng toàn cục: {exc}")

        self.set_status("Trạng thái: Sẵn sàng")

    def _on_close(self):
        self.engine.stop()
        self._stop_global_listener()
        for lst in (self._mouse_listener, self._key_listener):
            if lst:
                try:
                    lst.stop()
                except Exception:
                    pass
        self.root.destroy()

    def _get_cursor_xy(self):
        if pyautogui:
            pt = pyautogui.position()
            return int(pt.x), int(pt.y)
        return int(self.root.winfo_pointerx()), int(self.root.winfo_pointery())

    def _build_ui(self):
        top_bar = tk.Frame(self.root, bg=COLORS["toolbar"], padx=10, pady=8, highlightthickness=1, highlightbackground=COLORS["border"])
        top_bar.pack(fill=tk.X)

        home_menu = tk.Menu(self.root, tearoff=0, bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI", 9))
        home_menu.add_command(label="Mới", command=self.new_file)
        self._idx_new = home_menu.index(tk.END)
        home_menu.add_command(label="Mở", command=self.open_file)
        self._idx_open = home_menu.index(tk.END)
        home_menu.add_command(label="Lưu", command=self.save_file)
        self._idx_save = home_menu.index(tk.END)
        home_menu.add_separator()
        home_menu.add_command(label="Ghi thao tác", command=self.toggle_record)
        self._idx_rec = home_menu.index(tk.END)
        home_menu.add_command(label="Phát kịch bản", command=self.play_script)
        self._idx_play = home_menu.index(tk.END)
        home_menu.add_command(label="Tạm dừng", command=self.toggle_pause)
        self._idx_pause = home_menu.index(tk.END)
        home_menu.add_separator()
        home_menu.add_command(label="Dừng", command=self.stop_script)
        self._idx_stop = home_menu.index(tk.END)
        self.home_menu = home_menu

        def _show_home_menu():
            home_menu.tk_popup(home_btn.winfo_rootx(), home_btn.winfo_rooty() + home_btn.winfo_height() + 2)

        home_btn = make_color_button(top_bar, "Home ▾", COLORS["home"], COLORS["home_hover"], _show_home_menu)
        home_btn.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_click = make_color_button(top_bar, "Nhấp chuột (F9)", COLORS["click"], COLORS["click_hover"], self.open_click_builder_dialog)
        self.btn_click.pack(side=tk.LEFT, padx=3)
        make_color_button(top_bar, "Bàn phím", COLORS["key"], COLORS["key_hover"], self.open_keyboard_dialog).pack(side=tk.LEFT, padx=3)
        make_color_button(top_bar, "Chuyển cửa sổ", COLORS["win"], COLORS["win_hover"], self.open_active_window_dialog).pack(side=tk.LEFT, padx=3)
        make_color_button(top_bar, "Mở file", COLORS["file"], COLORS["file_hover"], self.open_file_target_dialog).pack(side=tk.LEFT, padx=3)
        make_color_button(top_bar, "Mở link web", COLORS["web"], COLORS["web_hover"], self.insert_or_open_web).pack(side=tk.LEFT, padx=3)
        make_color_button(top_bar, "Tìm hình ảnh", COLORS["img"], COLORS["img_hover"], self.open_image_search_dialog).pack(side=tk.LEFT, padx=3)
        make_color_button(top_bar, "Xử lý lỗi", COLORS["err"], COLORS["err_hover"], self.open_error_handler_dialog).pack(side=tk.LEFT, padx=3)
        make_color_button(top_bar, "Kiểm tra", COLORS["check"], COLORS["check_hover"], self.validate_script).pack(side=tk.LEFT, padx=3)
        make_color_button(top_bar, "Cài đặt", COLORS["cfg"], COLORS["cfg_hover"], self.open_settings_dialog).pack(side=tk.LEFT, padx=(8, 0))

        paned = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=10, pady=8)

        ed_frame = ttk.Labelframe(paned, text="Trình soạn thảo kịch bản (.vmcr)", padding=6)
        self.editor = scrolledtext.ScrolledText(
            ed_frame, height=20, font=("Consolas", 11), undo=True,
            bg=COLORS["editor_bg"], fg=COLORS["editor_fg"], insertbackground="#38BDF8",
            selectbackground="#2563EB", relief=tk.FLAT, bd=0, padx=8, pady=6,
        )
        self.editor.pack(fill=tk.BOTH, expand=True)
        paned.add(ed_frame, weight=3)

        log_frame = ttk.Labelframe(paned, text="Nhật ký thực thi", padding=6)
        self.log_box = scrolledtext.ScrolledText(
            log_frame, height=8, font=("Consolas", 10), state=tk.DISABLED,
            bg=COLORS["log_bg"], fg=COLORS["log_fg"], relief=tk.FLAT, bd=0, padx=8, pady=6,
        )
        self.log_box.pack(fill=tk.BOTH, expand=True)
        paned.add(log_frame, weight=1)

        self.status_var = tk.StringVar(value="Trạng thái: Sẵn sàng")
        tk.Label(
            self.root, textvariable=self.status_var, bg=COLORS["editor_bg"], fg="#38BDF8",
            anchor=tk.W, padx=12, pady=6, font=("Segoe UI", 9, "bold"),
        ).pack(fill=tk.X, side=tk.BOTTOM)

    def set_status(self, text):
        hk = self.settings["hotkeys"]
        info = (
            f"{text} | Lặp: {self.settings['repeat']} | Tốc độ: {self.settings['speed']}x "
            f"| Bắt vị trí: {hk['click']} | Dừng mọi cửa sổ: {hk['stop']}"
        )
        self.root.after(0, lambda: self.status_var.set(info))

    def append_log(self, text):
        ts = time.strftime("%H:%M:%S")
        def _write():
            self.log_box.configure(state=tk.NORMAL)
            self.log_box.insert(tk.END, f"[{ts}] {text}\n")
            self.log_box.see(tk.END)
            self.log_box.configure(state=tk.DISABLED)
        self.root.after(0, _write)

    def insert_snippet(self, snippet):
        self.editor.insert(tk.INSERT, snippet)
        self.editor.focus_set()

    def validate_script(self):
        labels, refs, errors = set(), [], []
        for i, ln in enumerate(self.editor.get("1.0", tk.END).splitlines(), 1):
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
            messagebox.showinfo("Kết quả kiểm tra", "Kịch bản hợp lệ.")

    def capture_point_with_hotkey(self, on_captured, hotkey_label=None):
        hk_label = hotkey_label or self.settings["hotkeys"].get("click", "F9")
        picker = tk.Toplevel(self.root)
        picker.title(f"Bắt tọa độ nhấp chuột ({hk_label})")
        picker.geometry("420x195")
        picker.attributes("-topmost", True)
        picker.transient(self.root)
        picker.configure(bg=COLORS["panel"])

        coord_var = tk.StringVar(value="X: 0 | Y: 0")
        done = {"value": False}
        listener_holder = {"kb": None}

        tk.Label(
            picker,
            text=f"1. Di chuyển chuột tới vị trí cần nhấn.\n2. Nhấn [{hk_label}] hoặc bấm nút chốt.",
            bg=COLORS["panel"], fg=COLORS["text"], justify=tk.LEFT, padx=12, pady=10,
        ).pack(anchor=tk.W)
        tk.Label(picker, textvariable=coord_var, bg=COLORS["panel"], fg=COLORS["click"], font=("Consolas", 14, "bold"), padx=12).pack(anchor=tk.W)

        def _finish(cx, cy):
            if done["value"]:
                return
            done["value"] = True
            if listener_holder["kb"]:
                try:
                    listener_holder["kb"].stop()
                except Exception:
                    pass
            if picker.winfo_exists():
                picker.destroy()
            on_captured(cx, cy)

        def _tick():
            if not done["value"] and picker.winfo_exists():
                cx, cy = self._get_cursor_xy()
                coord_var.set(f"X: {cx}  |  Y: {cy}")
                picker.after(40, _tick)

        target_key = hotkey_to_pynput_key(hk_label) or (keyboard.Key.f9 if keyboard else None)
        if keyboard:
            def _on_press(key):
                if done["value"]:
                    return False
                if target_key and key == target_key:
                    cx, cy = self._get_cursor_xy()
                    self.root.after(0, lambda: _finish(cx, cy))
                    return False
                if key == keyboard.Key.esc:
                    self.root.after(0, picker.destroy)
                    return False
            kb = keyboard.Listener(on_press=_on_press)
            listener_holder["kb"] = kb
            kb.start()

        seq = hotkey_to_tk_sequence(hk_label)
        if seq:
            picker.bind(seq, lambda _e: _finish(*self._get_cursor_xy()))
        picker.bind("<Escape>", lambda _e: picker.destroy())

        btns = tk.Frame(picker, bg=COLORS["panel"], padx=10, pady=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, f"Chốt tọa độ ({hk_label})", COLORS["click"], COLORS["click_hover"], lambda: _finish(*self._get_cursor_xy())).pack(side=tk.LEFT, padx=4)
        make_color_button(btns, "Hủy (Esc)", COLORS["pause"], COLORS["pause_hover"], picker.destroy).pack(side=tk.RIGHT, padx=4)
        _tick()

    def _capture_region_from_active_window(self, parent_win, img_var, window_title=""):
        if not ImageGrab or not ImageTk:
            messagebox.showwarning("Thiếu Pillow", "Cần cài Pillow: pip install pillow")
            return
        if window_title:
            activate_window_by_title(window_title)
            time.sleep(0.25)

        parent_win.withdraw()
        self.root.withdraw()
        time.sleep(0.2)

        try:
            full_img = ImageGrab.grab(all_screens=True)
        except TypeError:
            full_img = ImageGrab.grab()
        except Exception as exc:
            self.root.deiconify()
            parent_win.deiconify()
            messagebox.showerror("Lỗi chụp ảnh", str(exc))
            return

        snip = tk.Toplevel(self.root)
        snip.overrideredirect(True)
        snip.attributes("-topmost", True)
        w, h = full_img.size
        snip.geometry(f"{w}x{h}+0+0")
        snip.lift()
        snip.focus_force()

        tk_img = ImageTk.PhotoImage(full_img)
        canvas = tk.Canvas(snip, width=w, height=h, highlightthickness=0, cursor="crosshair")
        canvas.pack(fill=tk.BOTH, expand=True)
        canvas.create_image(0, 0, anchor=tk.NW, image=tk_img)
        canvas._tk_img = tk_img
        canvas.create_text(
            16, 16, anchor=tk.NW,
            text="Kéo chuột chọn vùng | Chuột phải hoặc Esc để hủy",
            fill="#FFFFFF", font=("Segoe UI", 10, "bold")
        )

        state = {"x0": None, "y0": None, "rect": None, "saved_path": None, "closed": False}

        def _close_snip(_e=None):
            if state["closed"]:
                return
            state["closed"] = True
            try:
                snip.grab_release()
            except Exception:
                pass
            if snip.winfo_exists():
                snip.destroy()

        def _down(e):
            state["x0"], state["y0"] = e.x, e.y
            if state["rect"]:
                canvas.delete(state["rect"])
            state["rect"] = canvas.create_rectangle(e.x, e.y, e.x, e.y, outline="#EF4444", width=2)

        def _move(e):
            if state["x0"] is not None and state["rect"]:
                canvas.coords(state["rect"], state["x0"], state["y0"], e.x, e.y)

        def _up(e):
            if state["x0"] is None:
                return
            x1, y1 = min(state["x0"], e.x), min(state["y0"], e.y)
            x2, y2 = max(state["x0"], e.x), max(state["y0"], e.y)
            if x2 - x1 >= 8 and y2 - y1 >= 8:
                os.makedirs(CAPTURE_DIR, exist_ok=True)
                out_path = os.path.normpath(os.path.join(CAPTURE_DIR, f"vung_{time.strftime('%Y%m%d_%H%M%S')}.png"))
                full_img.crop((x1, y1, x2, y2)).save(out_path)
                state["saved_path"] = out_path
            _close_snip()

        canvas.bind("<ButtonPress-1>", _down)
        canvas.bind("<B1-Motion>", _move)
        canvas.bind("<ButtonRelease-1>", _up)
        canvas.bind("<ButtonPress-3>", _close_snip)
        snip.bind("<ButtonPress-3>", _close_snip)
        snip.bind("<Escape>", _close_snip)
        canvas.bind("<Escape>", _close_snip)
        snip.protocol("WM_DELETE_WINDOW", _close_snip)

        try:
            snip.grab_set()
            snip.wait_window()
        finally:
            try:
                snip.grab_release()
            except Exception:
                pass
            self.root.deiconify()
            if parent_win.winfo_exists():
                parent_win.deiconify()
                parent_win.lift()

        if state["saved_path"]:
            img_var.set(state["saved_path"])
            self.append_log(f"Đã chụp ảnh mẫu: {state['saved_path']}")

    def open_settings_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Cài đặt VietMacro Studio")
        win.geometry("480x430")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])

        run_box = ttk.Labelframe(win, text="Thực thi kịch bản", padding=12)
        run_box.pack(fill=tk.X, padx=12, pady=(12, 6))
        repeat_var = tk.StringVar(value=self.settings["repeat"])
        speed_var = tk.StringVar(value=self.settings["speed"])

        r_row = tk.Frame(run_box, bg=COLORS["panel"])
        r_row.pack(fill=tk.X, pady=4)
        tk.Label(r_row, text="Số lần lặp (0 = vô hạn):", bg=COLORS["panel"], width=22, anchor=tk.W).pack(side=tk.LEFT)
        ttk.Entry(r_row, textvariable=repeat_var, width=10).pack(side=tk.LEFT)

        s_row = tk.Frame(run_box, bg=COLORS["panel"])
        s_row.pack(fill=tk.X, pady=4)
        tk.Label(s_row, text="Tốc độ:", bg=COLORS["panel"], width=22, anchor=tk.W).pack(side=tk.LEFT)
        ttk.Combobox(s_row, textvariable=speed_var, values=["0.5", "1.0", "1.5", "2.0"], width=8, state="readonly").pack(side=tk.LEFT)

        hk_box = ttk.Labelframe(win, text="Phím tắt ứng dụng", padding=12)
        hk_box.pack(fill=tk.BOTH, expand=True, padx=12, pady=6)
        vars_map = {}
        for key, lbl in [
            ("new", "Mới"), ("open", "Mở"), ("save", "Lưu"), ("record", "Ghi thao tác"),
            ("play", "Phát kịch bản"), ("click", "Bắt tọa độ"), ("stop", "Dừng toàn cục"),
        ]:
            row = tk.Frame(hk_box, bg=COLORS["panel"])
            row.pack(fill=tk.X, pady=3)
            tk.Label(row, text=f"{lbl}:", bg=COLORS["panel"], width=22, anchor=tk.W).pack(side=tk.LEFT)
            v = tk.StringVar(value=self.settings["hotkeys"].get(key, ""))
            ttk.Entry(row, textvariable=v, width=18).pack(side=tk.LEFT)
            vars_map[key] = v

        def _save():
            self.settings["repeat"] = str(max(0, _safe_int(repeat_var.get(), 1)))
            self.settings["speed"] = str(max(0.1, _safe_float(speed_var.get(), 1.0)))
            for k, v in vars_map.items():
                if v.get().strip():
                    self.settings["hotkeys"][k] = v.get().strip()
            save_settings(self.settings)
            self._apply_bindings_and_listener()
            win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, "Lưu & Áp dụng", COLORS["cfg"], COLORS["cfg_hover"], _save).pack(side=tk.LEFT)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT)

    def open_image_search_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Tìm kiếm theo hình ảnh")
        win.geometry("560x420")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])

        open_titles = [t for t in list_open_windows() if "VietMacro Studio" not in t]
        win_var = tk.StringVar(value=open_titles[0] if open_titles else "")
        win_row = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=8)
        win_row.pack(fill=tk.X)
        tk.Label(win_row, text="Cửa sổ/tab:", bg=COLORS["panel"]).pack(side=tk.LEFT)
        ttk.Combobox(win_row, textvariable=win_var, values=open_titles).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)

        img_var = tk.StringVar()
        img_row = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=4)
        img_row.pack(fill=tk.X)
        ttk.Entry(img_row, textvariable=img_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        make_color_button(img_row, "Chụp vùng ảnh", COLORS["img"], COLORS["img_hover"], lambda: self._capture_region_from_active_window(win, img_var, win_var.get()), padx=8, pady=3).pack(side=tk.LEFT, padx=(0, 4))
        ttk.Button(img_row, text="File...", command=lambda: img_var.set(os.path.normpath(filedialog.askopenfilename() or img_var.get()))).pack(side=tk.RIGHT)

        opt_row = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=6)
        opt_row.pack(fill=tk.X)
        timeout_var = tk.StringVar(value="5000")
        conf_var = tk.StringVar(value="0.8")
        tk.Label(opt_row, text="Tối đa (ms):", bg=COLORS["panel"]).pack(side=tk.LEFT)
        ttk.Entry(opt_row, textvariable=timeout_var, width=8).pack(side=tk.LEFT, padx=(4, 14))
        tk.Label(opt_row, text="Độ khớp:", bg=COLORS["panel"]).pack(side=tk.LEFT)
        ttk.Entry(opt_row, textvariable=conf_var, width=6).pack(side=tk.LEFT, padx=4)

        action_var = tk.StringVar(value="click")
        x_var, y_var = tk.StringVar(), tk.StringVar()
        ttk.Radiobutton(win, text="Click chuột (bỏ trống X/Y để click giữa ảnh)", variable=action_var, value="click").pack(anchor=tk.W, padx=16)
        xy_row = tk.Frame(win, bg=COLORS["panel"], padx=32, pady=4)
        xy_row.pack(fill=tk.X)
        ttk.Entry(xy_row, textvariable=x_var, width=8).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Entry(xy_row, textvariable=y_var, width=8).pack(side=tk.LEFT, padx=(0, 8))
        make_color_button(xy_row, "Lấy vị trí", COLORS["click"], COLORS["click_hover"], lambda: (win.withdraw(), self.capture_point_with_hotkey(lambda cx, cy: (x_var.set(str(cx)), y_var.set(str(cy)), win.deiconify()))), padx=8, pady=3).pack(side=tk.LEFT)

        url_var = tk.StringVar(value="https://www.google.com")
        ttk.Radiobutton(win, text="Mở tab mới", variable=action_var, value="tab").pack(anchor=tk.W, padx=16, pady=(8, 2))
        ttk.Entry(win, textvariable=url_var).pack(fill=tk.X, padx=32, pady=4)

        def _insert():
            if not img_var.get().strip():
                messagebox.showwarning("Thiếu ảnh mẫu", "Hãy chụp vùng ảnh hoặc chọn file ảnh.")
                return
            if action_var.get() == "click":
                extra = f" x_click={x_var.get().strip()} y_click={y_var.get().strip()}" if x_var.get().strip() and y_var.get().strip() else ""
                self.insert_snippet(f'TIM_HINH_VA_CLICK mau_anh="{img_var.get().strip()}"{extra} toi_da_ms={timeout_var.get()} nguong_khop={conf_var.get()}\n')
            else:
                u = url_var.get().strip()
                if u and not re.match(r"^https?://", u, flags=re.IGNORECASE):
                    u = "https://" + u
                self.insert_snippet(f'TIM_HINH_MO_TAB mau_anh="{img_var.get().strip()}" url="{u}" toi_da_ms={timeout_var.get()} nguong_khop={conf_var.get()}\n')
            win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=12)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, "Chèn vào kịch bản", COLORS["img"], COLORS["img_hover"], _insert).pack(side=tk.LEFT)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT)

    def open_click_builder_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Công cụ Nhấp chuột")
        win.geometry("460x220")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])
        x_var, y_var = tk.StringVar(value="500"), tk.StringVar(value="500")
        btn_var, kieu_var = tk.StringVar(value="trai"), tk.StringVar(value="don")

        row1 = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=12)
        row1.pack(fill=tk.X)
        ttk.Entry(row1, textvariable=x_var, width=8).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Entry(row1, textvariable=y_var, width=8).pack(side=tk.LEFT, padx=(0, 10))
        make_color_button(row1, f"Lấy vị trí ({self.settings['hotkeys']['click']})", COLORS["click"], COLORS["click_hover"], lambda: (win.withdraw(), self.capture_point_with_hotkey(lambda cx, cy: (x_var.set(str(cx)), y_var.set(str(cy)), win.deiconify()))), padx=8, pady=4).pack(side=tk.LEFT)

        row2 = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=6)
        row2.pack(fill=tk.X)
        ttk.Combobox(row2, textvariable=btn_var, values=["trai", "phai", "giua"], width=8, state="readonly").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Combobox(row2, textvariable=kieu_var, values=["don", "dup"], width=8, state="readonly").pack(side=tk.LEFT)

        btns = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=12)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, "Chèn lệnh", COLORS["click"], COLORS["click_hover"], lambda: (self.insert_snippet(f"NHAP_CHUOT x={x_var.get()} y={y_var.get()} nut={btn_var.get()} kieu={kieu_var.get()}\n"), win.destroy())).pack(side=tk.LEFT)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT)

    def open_error_handler_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Thiết lập Xử lý lỗi")
        win.geometry("540x325")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])
        mode_var = tk.StringVar(value="policy")
        lbl_var = tk.StringVar(value="BUOC_1")
        act_var = tk.StringVar(value="nhay")
        retry_var = tk.StringVar(value="2")
        delay_var = tk.StringVar(value="1000")

        tk.Radiobutton(win, text="1. Gắn nhãn NHAN", variable=mode_var, value="label", bg=COLORS["panel"]).pack(anchor=tk.W, padx=12, pady=(12, 2))
        tk.Radiobutton(win, text="2. Chèn quy tắc khi lỗi", variable=mode_var, value="policy", bg=COLORS["panel"]).pack(anchor=tk.W, padx=12, pady=2)

        box = tk.Frame(win, bg=COLORS["bg"], padx=12, pady=10)
        box.pack(fill=tk.X, padx=12, pady=8)
        ttk.Entry(box, textvariable=lbl_var, width=18).pack(side=tk.LEFT, padx=4)
        ttk.Combobox(box, textvariable=act_var, values=["nhay", "dong_popup", "mo_lai", "bo_qua", "dung"], width=12, state="readonly").pack(side=tk.LEFT, padx=4)
        ttk.Entry(box, textvariable=retry_var, width=6).pack(side=tk.LEFT, padx=4)
        ttk.Entry(box, textvariable=delay_var, width=8).pack(side=tk.LEFT, padx=4)

        def _insert():
            lbl = re.sub(r"\s+", "_", lbl_var.get().strip()) or "BUOC_1"
            if mode_var.get() == "label":
                self.insert_snippet(f"NHAN {lbl}\n")
            else:
                act = act_var.get()
                if act == "bo_qua":
                    self.insert_snippet(" loi=bo_qua")
                elif act == "dung":
                    self.insert_snippet(" loi=dung")
                else:
                    self.insert_snippet(f" loi={act} nhan={lbl} thu_lai={retry_var.get()} cho_thu_lai_ms={delay_var.get()}")
            win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, "Chèn vào kịch bản", COLORS["err"], COLORS["err_hover"], _insert).pack(side=tk.LEFT)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT)

    def open_keyboard_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Công cụ Bàn phím")
        win.geometry("540x320")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])
        mode_var = tk.StringVar(value="text")
        text_var = tk.StringVar(value="Nội dung cần nhập")
        type_mode_var = tk.StringVar(value="dan_clipboard")
        combo_var = tk.StringVar(value="ctrl+s")
        key_var = tk.StringVar(value="enter")

        ttk.Radiobutton(win, text="Gõ chữ / Dán", variable=mode_var, value="text").pack(anchor=tk.W, padx=12, pady=(10, 2))
        r1 = tk.Frame(win, bg=COLORS["panel"], padx=24)
        r1.pack(fill=tk.X)
        ttk.Entry(r1, textvariable=text_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        ttk.Combobox(r1, textvariable=type_mode_var, values=["dan_clipboard", "go_phim"], width=14, state="readonly").pack(side=tk.LEFT)

        ttk.Radiobutton(win, text="Tổ hợp phím", variable=mode_var, value="combo").pack(anchor=tk.W, padx=12, pady=(8, 2))
        ttk.Entry(win, textvariable=combo_var).pack(fill=tk.X, padx=24)

        ttk.Radiobutton(win, text="Phím đơn", variable=mode_var, value="key").pack(anchor=tk.W, padx=12, pady=(8, 2))
        ttk.Entry(win, textvariable=key_var).pack(fill=tk.X, padx=24)

        def _insert():
            if mode_var.get() == "text":
                esc = text_var.get().replace("\\", "\\\\").replace('"', '\\"')
                self.insert_snippet(f'GO_VAN_BAN "{esc}" che_do={type_mode_var.get()}\n')
            elif mode_var.get() == "combo":
                self.insert_snippet(f'TO_HOP_PHIM "{combo_var.get().strip()}"\n')
            else:
                self.insert_snippet(f"NHAN_PHIM {key_var.get().strip()}\n")
            win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=12)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, "Chèn", COLORS["key"], COLORS["key_hover"], _insert).pack(side=tk.LEFT)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT)

    def open_active_window_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Chuyển cửa sổ đang mở")
        win.geometry("540x360")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])
        lb = tk.Listbox(win, font=("Segoe UI", 10))
        lb.pack(fill=tk.BOTH, expand=True, padx=12, pady=10)
        for t in list_open_windows():
            if "VietMacro Studio" not in t:
                lb.insert(tk.END, t)

        def _insert():
            sel = lb.curselection()
            if sel:
                title = lb.get(sel[0]).replace('"', "")
                self.insert_snippet(f'CHUYEN_CUA_SO "{title}" cho_sau_ms=300\n')
                win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, "Chèn", COLORS["win"], COLORS["win_hover"], _insert).pack(side=tk.LEFT)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT)

    def open_file_target_dialog(self):
        p = filedialog.askopenfilename(title="Chọn file cần mở")
        if p:
            self.insert_snippet(f'MO_TEP "{os.path.normpath(p)}"\n')

    def insert_or_open_web(self):
        win = tk.Toplevel(self.root)
        win.title("Mở link web")
        win.geometry("420x130")
        win.transient(self.root)
        win.grab_set()
        var = tk.StringVar(value="https://www.google.com")
        ttk.Entry(win, textvariable=var).pack(fill=tk.X, padx=12, pady=16)
        make_color_button(win, "Chèn", COLORS["web"], COLORS["web_hover"], lambda: (self.insert_snippet(f'MO_TRANG_WEB "{var.get().strip()}"\n'), win.destroy())).pack(side=tk.LEFT, padx=12, pady=8)

    def new_file(self):
        self.current_file = None
        self.editor.delete("1.0", tk.END)

    def open_file(self):
        path = filedialog.askopenfilename(filetypes=[("VietMacro", "*.vmcr"), ("Text", "*.txt"), ("All", "*.*")])
        if path:
            with open(path, "r", encoding="utf-8") as f:
                self.editor.delete("1.0", tk.END)
                self.editor.insert("1.0", f.read())
            self.current_file = path

    def save_file(self):
        path = self.current_file or filedialog.asksaveasfilename(defaultextension=".vmcr", filetypes=[("VietMacro", "*.vmcr"), ("Text", "*.txt")])
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.editor.get("1.0", tk.END))
            self.current_file = path

    def toggle_record(self):
        if not mouse or not keyboard:
            messagebox.showwarning("Thiếu thư viện", "Cần cài pynput: pip install pynput")
            return
        stop_key = hotkey_to_pynput_key(self.settings["hotkeys"].get("stop", "F12")) or keyboard.Key.f12
        if not self.recording:
            self.recording = True
            with self._rec_lock:
                self.recorded_lines = ["# Kịch bản ghi tự động từ Windows"]
            self._last_event_time = time.time()
            self.set_status("Trạng thái: Đang ghi chuột & phím...")

            def on_click(x, y, button, pressed):
                if not self.recording or not pressed:
                    return
                now = time.time()
                dt = int((now - self._last_event_time) * 1000)
                self._last_event_time = now
                btn_vi = "phai" if button == mouse.Button.right else ("giua" if button == mouse.Button.middle else "trai")
                with self._rec_lock:
                    if dt > 120:
                        self.recorded_lines.append(f"CHO {dt}")
                    self.recorded_lines.append(f"NHAP_CHUOT x={int(x)} y={int(y)} nut={btn_vi} kieu=don")

            def on_press(key):
                if not self.recording:
                    return
                if key == stop_key:
                    self.root.after(0, self.toggle_record)
                    return False
                try:
                    ch = key.char
                    if ch and ch.isprintable():
                        esc = ch.replace("\\", "\\\\").replace('"', '\\"')
                        with self._rec_lock:
                            self.recorded_lines.append(f'GO_VAN_BAN "{esc}" che_do=go_phim')
                except AttributeError:
                    name = str(key).replace("Key.", "").upper()
                    if name not in ("CTRL_L", "CTRL_R", "SHIFT", "SHIFT_R", "ALT_L", "ALT_R"):
                        with self._rec_lock:
                            self.recorded_lines.append(f"NHAN_PHIM {name}")

            self._mouse_listener = mouse.Listener(on_click=on_click)
            self._key_listener = keyboard.Listener(on_press=on_press)
            self._mouse_listener.start()
            self._key_listener.start()
        else:
            self.recording = False
            for lst in (self._mouse_listener, self._key_listener):
                if lst:
                    try:
                        lst.stop()
                    except Exception:
                        pass
            self._mouse_listener = None
            self._key_listener = None
            with self._rec_lock:
                snippet = "\n" + "\n".join(self.recorded_lines) + "\n"
            self.editor.insert(tk.END, snippet)
            self.set_status("Trạng thái: Sẵn sàng")
            self.append_log("Đã dừng ghi và chèn kịch bản.")

    def play_script(self):
        if self.recording:
            self.toggle_record()
        text = self.editor.get("1.0", tk.END)
        threading.Thread(
            target=self.engine.run_script,
            args=(text, self.settings["repeat"] or "1", self.settings["speed"] or "1.0"),
            daemon=True,
        ).start()

    def toggle_pause(self):
        self.engine.toggle_pause()

    def stop_script(self):
        if self.recording:
            self.toggle_record()
        self.engine.stop()

    def _on_run_finished(self):
        pass


def main():
    root = tk.Tk()
    VietMacroWindowsApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
