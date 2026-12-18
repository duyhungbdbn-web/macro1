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
    from PIL import ImageGrab
except Exception:
    ImageGrab = None

try:
    from pynput import mouse, keyboard
except Exception:
    mouse = None
    keyboard = None


DEFAULT_SCRIPT = """# Kịch bản mẫu VietMacro Studio cho Windows (v4.6)
# Mẹo: Nhấn F12 (hoặc phím dừng trong Cài đặt) ở BẤT KỲ CỬA SỔ/TAB NÀO để dừng khẩn cấp.
# Mẹo: Bấm "Tìm hình ảnh" -> "Chụp từ cửa sổ/tab đang mở" để khoanh vùng trực tiếp trên màn hình.

NHAN BUOC_1
CHUYEN_CUA_SO "DuLieu" cho_sau_ms=400 loi=dung
GHI_LOG "San sang chay kich ban v4.6."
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
    """Chuyển chuỗi như 'Control-s' hoặc 'F12' sang '<Control-s>' / '<F12>'."""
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
        if len(key) == 1:
            return f"<{'-'.join(mods)}-{key.lower()}>"
        return f"<{'-'.join(mods)}-{key}>"
    return f"<{s}>"


def hotkey_to_pynput_key(hk_str):
    """Ánh xạ phím đơn (như F12, F11, Pause, Escape) sang pynput keyboard.Key."""
    if not keyboard:
        return None
    s = (hk_str or "").strip().strip("<>").lower()
    if "-" in s:
        return None
    mapping = {
        f"f{i}": getattr(keyboard.Key, f"f{i}", None) for i in range(1, 21)
    }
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
    btn.bind("<Enter>", lambda e: btn.configure(bg=hover_bg))
    btn.bind("<Leave>", lambda e: btn.configure(bg=bg))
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

    def enum_cb(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title or title in ignore_exact:
            return True
        if title not in titles:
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

    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    else:
        user32.ShowWindow(hwnd, 5)

    user32.keybd_event(0x12, 0, 0, 0)
    user32.SetForegroundWindow(hwnd)
    user32.keybd_event(0x12, 0, 2, 0)
    return True, found["title"]


def _extract_error_policy(rest):
    policy = {
        "loi": "dung",
        "thu_lai": 0,
        "cho_thu_lai_ms": 800.0,
        "nhan": "",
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
            elif k == "loi":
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

    def stop(self):
        if self.is_running:
            self.log("Đã nhận lệnh DỪNG KHẨN CẤP!")
        self.stop_event.set()
        self.pause_event.set()

    def toggle_pause(self):
        if not self.is_running:
            return
        if self.pause_event.is_set():
            self.pause_event.clear()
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
        m_folder = re.match(r"^(?:mở thư mục|mo thu muc|mở folder|mo folder)\s*:\s*(.+)$", line, flags=re.IGNORECASE)
        if m_folder:
            target = m_folder.group(1).strip().strip('"')
            return f'MO_THU_MUC "{target}"'

        m_file = re.match(r"^(?:mở tệp|mo tep|mở file|mo file|mở ứng dụng|mo ung dung)\s*:\s*(.+)$", line, flags=re.IGNORECASE)
        if m_file:
            target = m_file.group(1).strip().strip('"')
            return f'MO_TEP "{target}"'

        m_win = re.match(r"^(?:chuyển cửa sổ|chuyen cua so|chọn cửa sổ|chon cua so)\s*:\s*(.+)$", line, flags=re.IGNORECASE)
        if m_win:
            target = m_win.group(1).strip().strip('"')
            return f'CHUYEN_CUA_SO "{target}"'

        m_web = re.match(r"^(?:mở web|mở trang web|mo web|mo trang web)\s*:\s*(.+)$", line, flags=re.IGNORECASE)
        if m_web:
            url = m_web.group(1).strip().strip('"')
            return f'MO_TRANG_WEB "{url}"'

        m_wait = re.match(r"^(?:chờ|cho)\s+(\d+(?:\.\d+)?)\s*(?:ms)?$", line, flags=re.IGNORECASE)
        if m_wait:
            return f"CHO {m_wait.group(1)}"

        return line

    def _open_windows_target(self, target_path):
        clean_path = os.path.normpath(target_path.strip())
        if not clean_path:
            raise ValueError("Đường dẫn trống.")
        if sys.platform.startswith("win"):
            if os.path.isdir(clean_path):
                os.startfile(clean_path)
                return "thư mục", clean_path
            if os.path.exists(clean_path):
                os.startfile(clean_path)
                return "tệp", clean_path
            os.startfile(clean_path)
            return "tệp/lệnh", clean_path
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
                if use_conf:
                    loc = pyautogui.locateCenterOnScreen(img_path, confidence=float(confidence))
                else:
                    loc = pyautogui.locateCenterOnScreen(img_path)
                if loc is not None:
                    return (int(loc.x), int(loc.y))
            except TypeError:
                use_conf = False
                self.log("[LƯU Ý] Chưa có opencv-python, chuyển sang tìm ảnh khớp chính xác.")
            except Exception:
                pass
            self._wait_interruptible(0.25)
        return None

    def _set_clipboard_win(self, text):
        import subprocess
        escaped = text.replace("'", "''")
        ps_cmd = f"Set-Clipboard -Value '{escaped}'"
        subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], check=False)

    def _press_combo_safe(self, combo_str, speed):
        keys = [k.strip().lower() for k in combo_str.split("+") if k.strip()]
        if not keys or not pyautogui:
            return
        alias_map = {
            "ctrl": "ctrl",
            "control": "ctrl",
            "alt": "alt",
            "shift": "shift",
            "win": "win",
            "windows": "win",
            "del": "delete",
            "esc": "escape",
            "return": "enter",
            "pgup": "pageup",
            "pgdn": "pagedown",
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
                        idx = len(lines)
                        break

                    rest, policy = _extract_error_policy(parts[1:])
                    try:
                        self._execute_line(line_no, cmd, rest, speed)
                        retry_counts.pop(idx, None)
                        idx += 1
                    except Exception as exc:
                        self.log(f"[LỖI Dòng {line_no}] {exc}")
                        if policy["loi"] == "bo_qua":
                            self.log(f"[Xử lý lỗi] Bỏ qua dòng {line_no} và chạy tiếp.")
                            idx += 1
                        elif policy["loi"] == "nhay" and policy["nhan"] in labels:
                            used = retry_counts.get(idx, 0)
                            max_retry = policy["thu_lai"]
                            if max_retry == 0 or used < max_retry:
                                retry_counts[idx] = used + 1
                                target_lbl = policy["nhan"]
                                self.log(
                                    f"[Xử lý lỗi] Lặp lại từ nhãn '{target_lbl}' "
                                    f"(lần {retry_counts[idx]}/{max_retry if max_retry > 0 else '∞'})..."
                                )
                                self._wait_interruptible((policy["cho_thu_lai_ms"] / 1000.0) / speed)
                                idx = labels[target_lbl]
                            else:
                                self.log(f"[Xử lý lỗi] Đã vượt quá {max_retry} lần lặp lại. Dừng kịch bản.")
                                self.stop_event.set()
                                break
                        else:
                            self.log("[Xử lý lỗi] Dừng kịch bản ngay.")
                            self.stop_event.set()
                            break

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
                self.log(f"[Dòng {line_no}] Chưa thấy cửa sổ '{target_title}', đang mở đường dẫn: {fallback_path}")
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
            self.log(f"[Dòng {line_no}] Di chuyển chuột tới ({x}, {y})")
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
            self.log(f"[Dòng {line_no}] Đang tìm hình: {img_path} (tối đa {timeout_ms}ms)...")
            pos = self._find_image_on_screen(img_path, timeout_ms=timeout_ms, confidence=confidence)
            if pos:
                tx = int(float(self._interpolate(p["x_click"]))) if "x_click" in p else pos[0]
                ty = int(float(self._interpolate(p["y_click"]))) if "y_click" in p else pos[1]
                self.log(f"[Dòng {line_no}] ĐÃ THẤY hình tại {pos} -> Click chuột ({button}, {kieu}) tại ({tx}, {ty})")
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
            self.log(f"[Dòng {line_no}] Đang tìm hình để mở tab: {img_path} (tối đa {timeout_ms}ms)...")
            pos = self._find_image_on_screen(img_path, timeout_ms=timeout_ms, confidence=confidence)
            if pos:
                if url:
                    if not re.match(r"^https?://", url, flags=re.IGNORECASE):
                        url = "https://" + url
                    self.log(f"[Dòng {line_no}] ĐÃ THẤY hình tại {pos} -> Mở tab mới: {url}")
                    webbrowser.open_new_tab(url)
                else:
                    self.log(f"[Dòng {line_no}] ĐÃ THẤY hình tại {pos} -> Mở tab trình duyệt mới (Ctrl+T)")
                    if pyautogui:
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

            for r_idx in range(repeat_n):
                if self.stop_event.is_set():
                    break
                self.log(f"[Dòng {line_no}] Gõ văn bản ({mode}, lần {r_idx + 1}/{repeat_n}): {repr(text)}")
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
            for r_idx in range(repeat_n):
                if self.stop_event.is_set():
                    break
                self.log(f"[Dòng {line_no}] Nhấn phím: {key_name} (lần {r_idx + 1}/{repeat_n})")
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
            for r_idx in range(repeat_n):
                if self.stop_event.is_set():
                    break
                self.log(f"[Dòng {line_no}] Nhấn tổ hợp phím: {combo_raw} (lần {r_idx + 1}/{repeat_n})")
                self._press_combo_safe(combo_raw, speed)
                if wait_after_ms > 0:
                    self._wait_interruptible((wait_after_ms / 1000.0) / speed)

        elif cmd == "MO_THU_MUC":
            target = rest[0] if rest else ""
            if target.startswith('"') and target.endswith('"') and len(target) >= 2:
                target = target[1:-1]
            target = self._interpolate(target).strip()
            kind, norm_target = self._open_windows_target(target)
            self.log(f"[Dòng {line_no}] Mở {kind}: {norm_target}")

        elif cmd in ("MO_TEP", "MO_FILE", "MO_UNG_DUNG"):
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
            self.log(f"[Dòng {line_no}] Mở trang web: {url}")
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
                self.log(f"[Dòng {line_no}] Gán biến {var_name} = {self.variables[var_name]}")

        elif cmd == "GHI_LOG":
            msg = rest[0] if rest else ""
            if msg.startswith('"') and msg.endswith('"') and len(msg) >= 2:
                msg = msg[1:-1]
            msg = self._interpolate(msg)
            self.log(f"[LOG] {msg}")

        else:
            self.log(f"[Dòng {line_no}] Bỏ qua/chưa hỗ trợ trực tiếp lệnh: {cmd}")


class VietMacroWindowsApp:
    def __init__(self, root):
        self.root = root
        self.root.title("VietMacro Studio v4.6 - Tự Động Hóa Windows")
        self.root.geometry("1200x720")
        self.root.configure(bg=COLORS["bg"])
        self.settings = load_settings()
        self.current_file = None
        self.recording = False
        self.recorded_lines = []
        self._mouse_listener = None
        self._key_listener = None
        self._global_stop_listener = None
        self._bound_sequences = []

        self.engine = MacroEngine(
            log_callback=self.append_log,
            status_callback=self.set_status,
            on_finish_callback=self._on_run_finished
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
        style.configure("Card.TFrame", background=COLORS["panel"])
        style.configure("TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=("Segoe UI", 9))
        style.configure("TLabelframe", background=COLORS["panel"], bordercolor=COLORS["border"])
        style.configure("TLabelframe.Label", background=COLORS["panel"], foreground=COLORS["text"], font=("Segoe UI", 9, "bold"))
        style.configure("TEntry", padding=3)
        style.configure("TCombobox", padding=3)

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
                self.root.bind(seq, lambda e, cb=fn: cb())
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
                try:
                    if key == stop_key:
                        self.root.after(0, self.stop_script)
                except Exception:
                    pass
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
        if self._mouse_listener:
            try:
                self._mouse_listener.stop()
            except Exception:
                pass
        if self._key_listener:
            try:
                self._key_listener.stop()
            except Exception:
                pass
        self.root.destroy()

    def _get_cursor_xy(self):
        if pyautogui:
            pt = pyautogui.position()
            return int(pt.x), int(pt.y)
        return int(self.root.winfo_pointerx()), int(self.root.winfo_pointery())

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
            text=f"1. Di chuyển con trỏ chuột đến vị trí cần nhấn.\n2. Nhấn phím [{hk_label}] (hoặc bấm nút chốt bên dưới).",
            bg=COLORS["panel"],
            fg=COLORS["text"],
            font=("Segoe UI", 9),
            justify=tk.LEFT,
            padx=12,
            pady=10,
        ).pack(anchor=tk.W)

        tk.Label(
            picker,
            textvariable=coord_var,
            bg=COLORS["panel"],
            fg=COLORS["click"],
            font=("Consolas", 14, "bold"),
            padx=12,
            pady=4,
        ).pack(anchor=tk.W)

        def _finish_pick(cx, cy):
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

        def _update_live():
            if done["value"] or not picker.winfo_exists():
                return
            cx, cy = self._get_cursor_xy()
            coord_var.set(f"X: {cx}  |  Y: {cy}")
            picker.after(40, _update_live)

        target_pynput_key = hotkey_to_pynput_key(hk_label) or (keyboard.Key.f9 if keyboard else None)

        def _on_key_press(key):
            if done["value"]:
                return False
            if target_pynput_key and key == target_pynput_key:
                cx, cy = self._get_cursor_xy()
                self.root.after(0, lambda: _finish_pick(cx, cy))
                return False
            if keyboard and key == keyboard.Key.esc:
                done["value"] = True
                self.root.after(0, lambda: picker.destroy() if picker.winfo_exists() else None)
                return False

        if keyboard:
            kb_listener = keyboard.Listener(on_press=_on_key_press)
            listener_holder["kb"] = kb_listener
            kb_listener.start()

        seq = hotkey_to_tk_sequence(hk_label)
        if seq:
            picker.bind(seq, lambda e: _finish_pick(*self._get_cursor_xy()))
        picker.bind("<Escape>", lambda e: picker.destroy())

        def _on_close_p():
            done["value"] = True
            if listener_holder["kb"]:
                try:
                    listener_holder["kb"].stop()
                except Exception:
                    pass
            picker.destroy()

        picker.protocol("WM_DELETE_WINDOW", _on_close_p)

        btns = tk.Frame(picker, bg=COLORS["panel"], padx=10, pady=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, f"Chốt tọa độ ({hk_label})", COLORS["click"], COLORS["click_hover"], lambda: _finish_pick(*self._get_cursor_xy())).pack(side=tk.LEFT, padx=4)
        make_color_button(btns, "Hủy (Esc)", COLORS["pause"], COLORS["pause_hover"], _on_close_p).pack(side=tk.RIGHT, padx=4)

        _update_live()

    def open_settings_dialog(self):
        """Hộp thoại Cài đặt: đổi phím tắt, số lần lặp và tốc độ."""
        win = tk.Toplevel(self.root)
        win.title("Cài đặt VietMacro Studio")
        win.geometry("480x430")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])

        run_box = ttk.Labelframe(win, text="Thực thi kịch bản", padding=12)
        run_box.pack(fill=tk.X, padx=12, pady=(12, 6))

        r_row = tk.Frame(run_box, bg=COLORS["panel"])
        r_row.pack(fill=tk.X, pady=4)
        tk.Label(r_row, text="Số lần lặp (0 = vô hạn):", bg=COLORS["panel"], fg=COLORS["text"], width=22, anchor=tk.W).pack(side=tk.LEFT)
        repeat_var = tk.StringVar(value=self.settings["repeat"])
        ttk.Entry(r_row, textvariable=repeat_var, width=10).pack(side=tk.LEFT)

        s_row = tk.Frame(run_box, bg=COLORS["panel"])
        s_row.pack(fill=tk.X, pady=4)
        tk.Label(s_row, text="Tốc độ:", bg=COLORS["panel"], fg=COLORS["text"], width=22, anchor=tk.W).pack(side=tk.LEFT)
        speed_var = tk.StringVar(value=self.settings["speed"])
        ttk.Combobox(s_row, textvariable=speed_var, values=["0.5", "1.0", "1.5", "2.0"], width=8, state="readonly").pack(side=tk.LEFT)

        hk_box = ttk.Labelframe(win, text="Phím tắt ứng dụng (ví dụ: F9, F12, Control-s)", padding=12)
        hk_box.pack(fill=tk.BOTH, expand=True, padx=12, pady=6)

        labels = [
            ("new", "Mới"),
            ("open", "Mở"),
            ("save", "Lưu"),
            ("record", "Ghi thao tác"),
            ("play", "Phát kịch bản"),
            ("click", "Bắt tọa độ nhấp chuột"),
            ("stop", "Dừng khẩn cấp (toàn cục)"),
        ]
        vars_map = {}
        for key, lbl in labels:
            row = tk.Frame(hk_box, bg=COLORS["panel"])
            row.pack(fill=tk.X, pady=3)
            tk.Label(row, text=f"{lbl}:", bg=COLORS["panel"], fg=COLORS["text"], width=26, anchor=tk.W).pack(side=tk.LEFT)
            v = tk.StringVar(value=self.settings["hotkeys"].get(key, ""))
            ttk.Entry(row, textvariable=v, width=18).pack(side=tk.LEFT)
            vars_map[key] = v

        def _reset_default():
            repeat_var.set(DEFAULT_SETTINGS["repeat"])
            speed_var.set(DEFAULT_SETTINGS["speed"])
            for k, v in DEFAULT_SETTINGS["hotkeys"].items():
                vars_map[k].set(v)

        def _save_and_apply():
            rep = repeat_var.get().strip() or "1"
            spd = speed_var.get().strip() or "1.0"
            try:
                int(rep)
                float(spd)
            except ValueError:
                messagebox.showwarning("Giá trị không hợp lệ", "Số lần lặp phải là số nguyên, tốc độ phải là số thực.")
                return

            self.settings["repeat"] = rep
            self.settings["speed"] = spd
            for k, v in vars_map.items():
                val = v.get().strip()
                if val:
                    self.settings["hotkeys"][k] = val
            save_settings(self.settings)
            self._apply_bindings_and_listener()
            self.append_log(f"Đã lưu cài đặt (lặp={rep}, tốc độ={spd}x, dừng={self.settings['hotkeys']['stop']}).")
            win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Button(btns, text="Mặc định", command=_reset_default).pack(side=tk.LEFT)
        make_color_button(btns, "Lưu & Áp dụng", COLORS["cfg"], COLORS["cfg_hover"], _save_and_apply).pack(side=tk.LEFT, padx=8)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT)

    def _capture_region_from_active_window(self, parent_win, img_var, window_title=""):
        """Ẩn cửa sổ, tùy chọn đưa cửa sổ đang mở lên trước, cho kéo vùng chụp ảnh trên màn hình thật."""
        if not ImageGrab:
            messagebox.showwarning("Thiếu Pillow", "Cần cài Pillow (PIL) để chụp ảnh màn hình: pip install pillow")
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
            messagebox.showerror("Lỗi chụp ảnh", f"Không chụp được màn hình: {exc}")
            return

        snip = tk.Toplevel()
        snip.overrideredirect(True)
        snip.attributes("-topmost", True)
        w, h = full_img.size
        snip.geometry(f"{w}x{h}+0+0")

        from PIL import ImageTk
        tk_img = ImageTk.PhotoImage(full_img)
        canvas = tk.Canvas(snip, width=w, height=h, highlightthickness=0, cursor="crosshair")
        canvas.pack(fill=tk.BOTH, expand=True)
        canvas.create_image(0, 0, anchor=tk.NW, image=tk_img)
        canvas._tk_img = tk_img

        state = {"x0": None, "y0": None, "rect": None, "saved_path": None}

        def _on_down(e):
            state["x0"], state["y0"] = e.x, e.y
            if state["rect"]:
                canvas.delete(state["rect"])
            state["rect"] = canvas.create_rectangle(e.x, e.y, e.x, e.y, outline="#EF4444", width=2)

        def _on_move(e):
            if state["x0"] is None or not state["rect"]:
                return
            canvas.coords(state["rect"], state["x0"], state["y0"], e.x, e.y)

        def _on_up(e):
            if state["x0"] is None:
                return
            x1, y1 = min(state["x0"], e.x), min(state["y0"], e.y)
            x2, y2 = max(state["x0"], e.x), max(state["y0"], e.y)
            if x2 - x1 >= 8 and y2 - y1 >= 8:
                os.makedirs(CAPTURE_DIR, exist_ok=True)
                fname = f"vung_{time.strftime('%Y%m%d_%H%M%S')}.png"
                out_path = os.path.normpath(os.path.join(CAPTURE_DIR, fname))
                full_img.crop((x1, y1, x2, y2)).save(out_path)
                state["saved_path"] = out_path
            snip.destroy()

        canvas.bind("<ButtonPress-1>", _on_down)
        canvas.bind("<B1-Motion>", _on_move)
        canvas.bind("<ButtonRelease-1>", _on_up)
        snip.bind("<Escape>", lambda e: snip.destroy())

        snip.wait_window()
        self.root.deiconify()
        if parent_win.winfo_exists():
            parent_win.deiconify()
            parent_win.lift()

        if state["saved_path"]:
            img_var.set(state["saved_path"])
            self.append_log(f"Đã chụp ảnh mẫu từ màn hình đang mở: {state['saved_path']}")

    def open_image_search_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Tìm kiếm theo hình ảnh")
        win.geometry("560x420")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])

        pad = {"padx": 12, "pady": 4}
        tk.Label(win, text="1. Lấy ảnh từ cửa sổ/tab đang mở (hoặc chọn file có sẵn):", bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI", 9, "bold")).pack(anchor=tk.W, padx=12, pady=(10, 4))

        win_row = tk.Frame(win, bg=COLORS["panel"], padx=12)
        win_row.pack(fill=tk.X)
        tk.Label(win_row, text="Cửa sổ/tab:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        open_titles = [t for t in list_open_windows() if "VietMacro Studio" not in t]
        win_var = tk.StringVar(value=open_titles[0] if open_titles else "")
        win_combo = ttk.Combobox(win_row, textvariable=win_var, values=open_titles)
        win_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)

        def _refresh_wins():
            vals = [t for t in list_open_windows() if "VietMacro Studio" not in t]
            win_combo["values"] = vals
            if vals and not win_var.get():
                win_var.set(vals[0])

        ttk.Button(win_row, text="Làm mới", command=_refresh_wins).pack(side=tk.LEFT, padx=(0, 4))

        img_frame = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=4)
        img_frame.pack(fill=tk.X)
        img_var = tk.StringVar()
        ttk.Entry(img_frame, textvariable=img_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        make_color_button(
            img_frame,
            "Chụp vùng ảnh",
            COLORS["img"],
            COLORS["img_hover"],
            lambda: self._capture_region_from_active_window(win, img_var, win_var.get()),
            padx=8,
            pady=3,
        ).pack(side=tk.LEFT, padx=(0, 4))

        def _browse_img():
            p = filedialog.askopenfilename(
                title="Chọn ảnh mẫu",
                filetypes=[("Tệp hình ảnh", "*.png;*.jpg;*.jpeg;*.bmp"), ("Mọi tệp", "*.*")]
            )
            if p:
                img_var.set(os.path.normpath(p))

        ttk.Button(img_frame, text="File...", command=_browse_img).pack(side=tk.RIGHT)

        opt_frame = tk.Frame(win, bg=COLORS["panel"])
        opt_frame.pack(fill=tk.X, padx=12, pady=6)
        tk.Label(opt_frame, text="Chờ tối đa (ms):", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        timeout_var = tk.StringVar(value="5000")
        ttk.Entry(opt_frame, textvariable=timeout_var, width=8).pack(side=tk.LEFT, padx=(4, 16))
        tk.Label(opt_frame, text="Độ khớp (0.5 - 1.0):", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        conf_var = tk.StringVar(value="0.8")
        ttk.Entry(opt_frame, textvariable=conf_var, width=6).pack(side=tk.LEFT, padx=4)

        tk.Label(win, text="2. Khi TÌM THẤY hình ảnh, thực hiện:", bg=COLORS["panel"], fg=COLORS["text"]).pack(anchor=tk.W, **pad)
        action_var = tk.StringVar(value="click")

        ttk.Radiobutton(win, text="Click chuột vào vị trí chỉ định (bỏ trống X/Y để click ngay giữa hình)", variable=action_var, value="click").pack(anchor=tk.W, padx=20)
        xy_frame = tk.Frame(win, bg=COLORS["panel"])
        xy_frame.pack(fill=tk.X, padx=36, pady=4)
        tk.Label(xy_frame, text="Tọa độ X:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        x_var = tk.StringVar()
        ttk.Entry(xy_frame, textvariable=x_var, width=8).pack(side=tk.LEFT, padx=(4, 10))
        tk.Label(xy_frame, text="Tọa độ Y:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        y_var = tk.StringVar()
        ttk.Entry(xy_frame, textvariable=y_var, width=8).pack(side=tk.LEFT, padx=(4, 10))

        def _pick_click_xy():
            win.withdraw()
            def _done_xy(cx, cy):
                if win.winfo_exists():
                    x_var.set(str(cx))
                    y_var.set(str(cy))
                    action_var.set("click")
                    win.deiconify()
                    win.lift()
            self.capture_point_with_hotkey(_done_xy)

        make_color_button(xy_frame, "Lấy vị trí", COLORS["click"], COLORS["click_hover"], _pick_click_xy, padx=8, pady=3).pack(side=tk.LEFT)

        ttk.Radiobutton(win, text="Mở một tab trình duyệt mới (để trống link nếu muốn tab trắng Ctrl+T)", variable=action_var, value="tab").pack(anchor=tk.W, padx=20, pady=(8, 2))
        url_frame = tk.Frame(win, bg=COLORS["panel"])
        url_frame.pack(fill=tk.X, padx=36, pady=4)
        tk.Label(url_frame, text="Link web:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        url_var = tk.StringVar(value="https://www.google.com")
        ttk.Entry(url_frame, textvariable=url_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)

        def _insert_cmd():
            img_p = img_var.get().strip()
            if not img_p:
                messagebox.showwarning("Thiếu ảnh mẫu", "Vui lòng chụp vùng ảnh hoặc chọn tệp ảnh mẫu.")
                return
            t_ms = timeout_var.get().strip() or "5000"
            conf = conf_var.get().strip() or "0.8"

            if action_var.get() == "click":
                xv = x_var.get().strip()
                yv = y_var.get().strip()
                extra = f" x_click={xv} y_click={yv}" if xv and yv else ""
                line = f'TIM_HINH_VA_CLICK mau_anh="{img_p}"{extra} toi_da_ms={t_ms} nguong_khop={conf}\n'
            else:
                u = url_var.get().strip()
                if u and not re.match(r"^https?://", u, flags=re.IGNORECASE):
                    u = "https://" + u
                extra = f' url="{u}"' if u else ""
                line = f'TIM_HINH_MO_TAB mau_anh="{img_p}"{extra} toi_da_ms={t_ms} nguong_khop={conf}\n'

            self.insert_snippet(line)
            self.append_log(f"Đã chèn lệnh tìm hình ảnh: {img_p}")
            win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=12)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, "Chèn vào kịch bản", COLORS["img"], COLORS["img_hover"], _insert_cmd).pack(side=tk.LEFT, padx=4)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT, padx=4)

    def open_click_builder_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Công cụ Nhấp chuột")
        win.geometry("460x235")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])

        x_var = tk.StringVar(value="500")
        y_var = tk.StringVar(value="500")
        btn_var = tk.StringVar(value="trai")
        click_type_var = tk.StringVar(value="don")

        row1 = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=12)
        row1.pack(fill=tk.X)
        tk.Label(row1, text="Tọa độ X:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        ttk.Entry(row1, textvariable=x_var, width=8).pack(side=tk.LEFT, padx=(4, 14))
        tk.Label(row1, text="Tọa độ Y:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        ttk.Entry(row1, textvariable=y_var, width=8).pack(side=tk.LEFT, padx=(4, 12))

        def _start_pick():
            win.withdraw()
            def _after_pick(cx, cy):
                if win.winfo_exists():
                    x_var.set(str(cx))
                    y_var.set(str(cy))
                    win.deiconify()
                    win.lift()
                    self.append_log(f"Đã bắt vị trí nhấp chuột: X={cx}, Y={cy}")
            self.capture_point_with_hotkey(_after_pick)

        make_color_button(row1, f"Lấy vị trí ({self.settings['hotkeys']['click']})", COLORS["click"], COLORS["click_hover"], _start_pick, padx=8, pady=4).pack(side=tk.LEFT)

        row2 = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=6)
        row2.pack(fill=tk.X)
        tk.Label(row2, text="Nút chuột:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        ttk.Combobox(row2, textvariable=btn_var, values=["trai", "phai", "giua"], width=8, state="readonly").pack(side=tk.LEFT, padx=(4, 16))
        tk.Label(row2, text="Kiểu nhấp:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        ttk.Combobox(row2, textvariable=click_type_var, values=["don", "dup"], width=8, state="readonly").pack(side=tk.LEFT, padx=4)

        def _insert_click():
            xv = x_var.get().strip() or "0"
            yv = y_var.get().strip() or "0"
            line = f"NHAP_CHUOT x={xv} y={yv} nut={btn_var.get()} kieu={click_type_var.get()}\n"
            self.insert_snippet(line)
            self.append_log(f"Đã chèn lệnh nhấp chuột tại ({xv}, {yv})")
            win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=12)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, "Chèn lệnh vào kịch bản", COLORS["click"], COLORS["click_hover"], _insert_click).pack(side=tk.LEFT, padx=4)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT, padx=4)

    def open_error_handler_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Thiết lập Xử lý lỗi")
        win.geometry("540x325")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])

        mode_var = tk.StringVar(value="policy")
        label_name_var = tk.StringVar(value="BUOC_1")
        action_var = tk.StringVar(value="nhay")
        retry_var = tk.StringVar(value="2")
        delay_var = tk.StringVar(value="1000")

        tk.Label(win, text="Chọn thao tác cần chèn vào kịch bản:", bg=COLORS["panel"], fg=COLORS["text"], font=("Segoe UI", 10, "bold"), padx=12, pady=10).pack(anchor=tk.W)

        f_mode = tk.Frame(win, bg=COLORS["panel"], padx=12)
        f_mode.pack(fill=tk.X)
        tk.Radiobutton(f_mode, text="1. Gắn thẻ đánh dấu bước (NHAN)", variable=mode_var, value="label", bg=COLORS["panel"], fg=COLORS["text"], activebackground=COLORS["panel"]).pack(anchor=tk.W, pady=2)
        tk.Radiobutton(f_mode, text="2. Chèn quy tắc khi dòng lệnh bị lỗi", variable=mode_var, value="policy", bg=COLORS["panel"], fg=COLORS["text"], activebackground=COLORS["panel"]).pack(anchor=tk.W, pady=2)

        f_detail = tk.Frame(win, bg=COLORS["bg"], padx=12, pady=10, highlightthickness=1, highlightbackground=COLORS["border"])
        f_detail.pack(fill=tk.X, padx=12, pady=8)

        r1 = tk.Frame(f_detail, bg=COLORS["bg"])
        r1.pack(fill=tk.X, pady=4)
        tk.Label(r1, text="Tên nhãn bước:", bg=COLORS["bg"], fg=COLORS["text"], width=18, anchor=tk.W).pack(side=tk.LEFT)
        ttk.Entry(r1, textvariable=label_name_var, width=20).pack(side=tk.LEFT, padx=4)

        r2 = tk.Frame(f_detail, bg=COLORS["bg"])
        r2.pack(fill=tk.X, pady=4)
        tk.Label(r2, text="Khi gặp lỗi thì:", bg=COLORS["bg"], fg=COLORS["text"], width=18, anchor=tk.W).pack(side=tk.LEFT)
        ttk.Combobox(r2, textvariable=action_var, values=["nhay", "dung", "bo_qua"], width=12, state="readonly").pack(side=tk.LEFT, padx=4)
        tk.Label(r2, text="(nhay = quay lại nhãn)", bg=COLORS["bg"], fg=COLORS["muted"]).pack(side=tk.LEFT, padx=4)

        r3 = tk.Frame(f_detail, bg=COLORS["bg"])
        r3.pack(fill=tk.X, pady=4)
        tk.Label(r3, text="Số lần lặp lại tối đa:", bg=COLORS["bg"], fg=COLORS["text"], width=18, anchor=tk.W).pack(side=tk.LEFT)
        ttk.Entry(r3, textvariable=retry_var, width=6).pack(side=tk.LEFT, padx=4)
        tk.Label(r3, text="Chờ (ms):", bg=COLORS["bg"], fg=COLORS["text"]).pack(side=tk.LEFT, padx=(12, 4))
        ttk.Entry(r3, textvariable=delay_var, width=8).pack(side=tk.LEFT)

        def _insert_err():
            lbl = re.sub(r"\s+", "_", label_name_var.get().strip()) or "BUOC_1"
            if mode_var.get() == "label":
                self.insert_snippet(f"NHAN {lbl}\n")
                self.append_log(f"Đã chèn nhãn bước: {lbl}")
            else:
                act = action_var.get()
                if act == "nhay":
                    rep = retry_var.get().strip() or "2"
                    dl = delay_var.get().strip() or "1000"
                    snippet = f" loi=nhay nhan={lbl} thu_lai={rep} cho_thu_lai_ms={dl}"
                elif act == "bo_qua":
                    snippet = " loi=bo_qua"
                else:
                    snippet = " loi=dung"
                self.insert_snippet(snippet)
                self.append_log(f"Đã chèn quy tắc xử lý lỗi:{snippet}")
            win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, "Chèn vào kịch bản", COLORS["err"], COLORS["err_hover"], _insert_err).pack(side=tk.LEFT, padx=4)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT, padx=4)

    def open_keyboard_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Công cụ Bàn phím")
        win.geometry("565x395")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])

        mode_var = tk.StringVar(value="combo")
        text_var = tk.StringVar(value="Nội dung cần thêm")
        type_mode_var = tk.StringVar(value="dan_clipboard")

        ctrl_var = tk.BooleanVar(value=True)
        alt_var = tk.BooleanVar(value=False)
        shift_var = tk.BooleanVar(value=False)
        win_key_var = tk.BooleanVar(value=False)
        combo_main_var = tk.StringVar(value="s")

        single_key_var = tk.StringVar(value="enter")
        repeat_var = tk.StringVar(value="1")
        wait_after_var = tk.StringVar(value="200")

        mode_box = ttk.Labelframe(win, text="1. Chọn kiểu thao tác bàn phím", padding=10)
        mode_box.pack(fill=tk.X, padx=12, pady=(10, 6))
        ttk.Radiobutton(mode_box, text="Tổ hợp phím", variable=mode_var, value="combo").pack(side=tk.LEFT, padx=(0, 14))
        ttk.Radiobutton(mode_box, text="Gõ chữ / Dữ liệu", variable=mode_var, value="text").pack(side=tk.LEFT, padx=(0, 14))
        ttk.Radiobutton(mode_box, text="Phím đơn", variable=mode_var, value="key").pack(side=tk.LEFT)

        combo_box = ttk.Labelframe(win, text="2. Kết hợp các nút", padding=10)
        combo_box.pack(fill=tk.X, padx=12, pady=4)

        mod_row = ttk.Frame(combo_box)
        mod_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Checkbutton(mod_row, text="Ctrl", variable=ctrl_var).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Checkbutton(mod_row, text="Alt", variable=alt_var).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Checkbutton(mod_row, text="Shift", variable=shift_var).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Checkbutton(mod_row, text="Win", variable=win_key_var).pack(side=tk.LEFT, padx=(0, 14))

        ttk.Label(mod_row, text="Phím chính:").pack(side=tk.LEFT)
        combo_keys = [
            "s", "c", "v", "x", "a", "z", "y", "f", "n", "o", "p", "w", "t", "r",
            "enter", "tab", "escape", "space", "backspace", "delete", "home", "end",
            "up", "down", "left", "right",
            "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12"
        ]
        ttk.Combobox(mod_row, textvariable=combo_main_var, values=combo_keys, width=12).pack(side=tk.LEFT, padx=6)

        preset_row = ttk.Frame(combo_box)
        preset_row.pack(fill=tk.X)
        ttk.Label(preset_row, text="Mẫu nhanh:").pack(side=tk.LEFT, padx=(0, 6))

        def _apply_preset(preset_str):
            mode_var.set("combo")
            parts = [p.strip().lower() for p in preset_str.split("+")]
            ctrl_var.set("ctrl" in parts)
            alt_var.set("alt" in parts)
            shift_var.set("shift" in parts)
            win_key_var.set("win" in parts)
            non_mods = [p for p in parts if p not in ("ctrl", "alt", "shift", "win")]
            if non_mods:
                combo_main_var.set(non_mods[-1])

        for label, preset in [
            ("Lưu (Ctrl+S)", "ctrl+s"),
            ("Lưu mới (Ctrl+Shift+S)", "ctrl+shift+s"),
            ("Copy (Ctrl+C)", "ctrl+c"),
            ("Dán (Ctrl+V)", "ctrl+v"),
            ("Chọn hết (Ctrl+A)", "ctrl+a"),
        ]:
            ttk.Button(preset_row, text=label, command=lambda p=preset: _apply_preset(p)).pack(side=tk.LEFT, padx=2)

        text_box = ttk.Labelframe(win, text="3. Gõ chữ (\\n xuống dòng, \\t sang Tab)", padding=10)
        text_box.pack(fill=tk.X, padx=12, pady=4)

        t_row1 = ttk.Frame(text_box)
        t_row1.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(t_row1, text="Nội dung:").pack(side=tk.LEFT)
        ttk.Entry(t_row1, textvariable=text_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)

        t_row2 = ttk.Frame(text_box)
        t_row2.pack(fill=tk.X)
        ttk.Label(t_row2, text="Cách nhập:").pack(side=tk.LEFT)
        ttk.Combobox(t_row2, textvariable=type_mode_var, values=["dan_clipboard", "go_phim"], width=16, state="readonly").pack(side=tk.LEFT, padx=6)
        ttk.Label(t_row2, text="(dan_clipboard: hỗ trợ tiếng Việt có dấu)").pack(side=tk.LEFT)

        extra_box = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=6)
        extra_box.pack(fill=tk.X)

        tk.Label(extra_box, text="Phím đơn:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        single_keys = [
            "enter", "tab", "escape", "space", "backspace", "delete",
            "home", "end", "pageup", "pagedown", "up", "down", "left", "right",
            "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12"
        ]
        ttk.Combobox(extra_box, textvariable=single_key_var, values=single_keys, width=11).pack(side=tk.LEFT, padx=(4, 14))

        tk.Label(extra_box, text="Lặp:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        ttk.Entry(extra_box, textvariable=repeat_var, width=6).pack(side=tk.LEFT, padx=(4, 14))

        tk.Label(extra_box, text="Chờ sau (ms):", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        ttk.Entry(extra_box, textvariable=wait_after_var, width=8).pack(side=tk.LEFT, padx=4)

        def _build_combo_string():
            selected = []
            if ctrl_var.get():
                selected.append("ctrl")
            if alt_var.get():
                selected.append("alt")
            if shift_var.get():
                selected.append("shift")
            if win_key_var.get():
                selected.append("win")
            main_k = combo_main_var.get().strip().lower()
            if main_k and main_k not in selected:
                selected.append(main_k)
            return "+".join(selected)

        def _insert_keyboard_cmd():
            rep = repeat_var.get().strip() or "1"
            wait_ms = wait_after_var.get().strip() or "0"
            suffix = f" lap={rep} cho_sau_ms={wait_ms}"
            m = mode_var.get()
            if m == "combo":
                combo_str = _build_combo_string()
                if not combo_str:
                    messagebox.showwarning("Thiếu phím", "Vui lòng chọn ít nhất một phím cho tổ hợp.")
                    return
                line = f'TO_HOP_PHIM "{combo_str}"{suffix}\n'
            elif m == "text":
                raw_t = text_var.get().replace('"', '\\"')
                line = f'GO_VAN_BAN "{raw_t}" che_do={type_mode_var.get()}{suffix}\n'
            else:
                sk = single_key_var.get().strip().lower() or "enter"
                line = f"NHAN_PHIM {sk}{suffix}\n"
            self.insert_snippet(line)
            win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=10, pady=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, "Chèn vào kịch bản", COLORS["key"], COLORS["key_hover"], _insert_keyboard_cmd).pack(side=tk.LEFT, padx=4)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT, padx=4)

    def open_active_window_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Chuyển giữa các thư mục / cửa sổ đang mở")
        win.geometry("560x390")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])

        tk.Label(win, text="Chọn thư mục hoặc cửa sổ đang mở trên Windows để đưa lên trước:", bg=COLORS["panel"], fg=COLORS["text"], padx=12, pady=10).pack(anchor=tk.W)

        list_frame = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=4)
        list_frame.pack(fill=tk.BOTH, expand=True)

        scrollbar = ttk.Scrollbar(list_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        listbox = tk.Listbox(list_frame, font=("Segoe UI", 10), yscrollcommand=scrollbar.set, height=10, selectbackground=COLORS["win"])
        listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.config(command=listbox.yview)

        selected_var = tk.StringVar()
        wait_var = tk.StringVar(value="300")
        fallback_var = tk.StringVar()

        def _refresh_list():
            listbox.delete(0, tk.END)
            for t in list_open_windows():
                if "VietMacro Studio" in t:
                    continue
                listbox.insert(tk.END, t)

        listbox.bind("<<ListboxSelect>>", lambda e: selected_var.set(listbox.get(listbox.curselection()[0])) if listbox.curselection() else None)

        edit_box = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=4)
        edit_box.pack(fill=tk.X)
        tk.Label(edit_box, text="Tên cửa sổ:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        ttk.Entry(edit_box, textvariable=selected_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)
        ttk.Button(edit_box, text="Làm mới", command=_refresh_list).pack(side=tk.RIGHT)

        opt_box = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=4)
        opt_box.pack(fill=tk.X)
        tk.Label(opt_box, text="Chờ sau khi chuyển (ms):", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        ttk.Entry(opt_box, textvariable=wait_var, width=8).pack(side=tk.LEFT, padx=(6, 14))

        fb_box = tk.Frame(win, bg=COLORS["panel"], padx=12, pady=4)
        fb_box.pack(fill=tk.X)
        tk.Label(fb_box, text="Đường dẫn dự phòng:", bg=COLORS["panel"], fg=COLORS["text"]).pack(side=tk.LEFT)
        ttk.Entry(fb_box, textvariable=fallback_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)

        def _browse_fallback():
            chosen = filedialog.askdirectory(title="Chọn thư mục dự phòng nếu cửa sổ bị đóng")
            if chosen:
                fallback_var.set(os.path.normpath(chosen))

        ttk.Button(fb_box, text="Duyệt...", command=_browse_fallback).pack(side=tk.RIGHT)

        def _build_line():
            title = selected_var.get().strip().replace('"', "")
            if not title:
                messagebox.showwarning("Chưa chọn cửa sổ", "Vui lòng chọn một cửa sổ trong danh sách hoặc nhập tên.")
                return None
            wait_ms = wait_var.get().strip() or "300"
            fb = fallback_var.get().strip().strip('"')
            extra = f' duong_dan="{fb}"' if fb else ""
            return f'CHUYEN_CUA_SO "{title}"{extra} cho_sau_ms={wait_ms}\n'

        def _insert_only():
            line = _build_line()
            if line:
                self.insert_snippet(line)
                win.destroy()

        def _focus_and_insert():
            line = _build_line()
            if line:
                title = selected_var.get().strip()
                self.insert_snippet(line)
                activate_window_by_title(title)
                win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=10, pady=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, "Chỉ chèn vào kịch bản", COLORS["win"], COLORS["win_hover"], _insert_only).pack(side=tk.LEFT, padx=4)
        make_color_button(btns, "Chuyển ngay & Chèn", COLORS["click"], COLORS["click_hover"], _focus_and_insert).pack(side=tk.LEFT, padx=4)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT, padx=4)

        _refresh_list()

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
            x = home_btn.winfo_rootx()
            y = home_btn.winfo_rooty() + home_btn.winfo_height() + 2
            home_menu.tk_popup(x, y)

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
        make_color_button(top_bar, "Cài đặt", COLORS["cfg"], COLORS["cfg_hover"], self.open_settings_dialog).pack(side=tk.LEFT, padx=(8, 0))

        paned = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=10, pady=8)

        ed_frame = ttk.Labelframe(paned, text="Trình soạn thảo kịch bản (.vmcr)", padding=6)
        self.editor = scrolledtext.ScrolledText(
            ed_frame,
            height=20,
            font=("Consolas", 11),
            undo=True,
            bg=COLORS["editor_bg"],
            fg=COLORS["editor_fg"],
            insertbackground="#38BDF8",
            selectbackground="#2563EB",
            relief=tk.FLAT,
            bd=0,
            padx=8,
            pady=6,
        )
        self.editor.pack(fill=tk.BOTH, expand=True)
        paned.add(ed_frame, weight=3)

        log_frame = ttk.Labelframe(paned, text="Nhật ký thực thi", padding=6)
        self.log_box = scrolledtext.ScrolledText(
            log_frame,
            height=8,
            font=("Consolas", 10),
            state=tk.DISABLED,
            bg=COLORS["log_bg"],
            fg=COLORS["log_fg"],
            relief=tk.FLAT,
            bd=0,
            padx=8,
            pady=6,
        )
        self.log_box.pack(fill=tk.BOTH, expand=True)
        paned.add(log_frame, weight=1)

        self.status_var = tk.StringVar(value="Trạng thái: Sẵn sàng")
        status_bar = tk.Label(
            self.root,
            textvariable=self.status_var,
            bg=COLORS["editor_bg"],
            fg="#38BDF8",
            anchor=tk.W,
            padx=12,
            pady=6,
            font=("Segoe UI", 9, "bold"),
        )
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)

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

    def open_file_target_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Mở / Chèn đường dẫn file")
        win.geometry("510x165")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])

        tk.Label(win, text="Chọn hoặc nhập đường dẫn file:", bg=COLORS["panel"], fg=COLORS["text"]).pack(anchor=tk.W, padx=12, pady=(12, 4))
        row = tk.Frame(win, bg=COLORS["panel"])
        row.pack(fill=tk.X, padx=12, pady=4)
        file_var = tk.StringVar()
        entry = ttk.Entry(row, textvariable=file_var)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        entry.focus_set()

        def _browse_file():
            chosen = filedialog.askopenfilename(title="Chọn file cần mở")
            if chosen:
                file_var.set(os.path.normpath(chosen))

        ttk.Button(row, text="Chọn file...", command=_browse_file).pack(side=tk.RIGHT)

        def _insert_only():
            p = os.path.normpath(file_var.get().strip().strip('"'))
            if p:
                self.insert_snippet(f'MO_TEP "{p}"\n')
            win.destroy()

        def _open_and_insert():
            p = os.path.normpath(file_var.get().strip().strip('"'))
            if p:
                self.insert_snippet(f'MO_TEP "{p}"\n')
                try:
                    self.engine._open_windows_target(p)
                except Exception as exc:
                    self.append_log(f"Không mở được ngay: {exc}")
            win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=10, pady=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        make_color_button(btns, "Chỉ chèn vào kịch bản", COLORS["file"], COLORS["file_hover"], _insert_only).pack(side=tk.LEFT, padx=4)
        make_color_button(btns, "Mở ngay & Chèn", COLORS["click"], COLORS["click_hover"], _open_and_insert).pack(side=tk.LEFT, padx=4)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT, padx=4)

    def insert_or_open_web(self):
        win = tk.Toplevel(self.root)
        win.title("Mở / Chèn đường link web")
        win.geometry("440x150")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=COLORS["panel"])

        tk.Label(win, text="Nhập đường link trang web:", bg=COLORS["panel"], fg=COLORS["text"]).pack(anchor=tk.W, padx=12, pady=(12, 4))
        url_var = tk.StringVar(value="https://www.google.com")
        entry = ttk.Entry(win, textvariable=url_var, width=52)
        entry.pack(padx=12, pady=4, fill=tk.X)
        entry.focus_set()

        def _clean():
            u = url_var.get().strip()
            if u and not re.match(r"^https?://", u, flags=re.IGNORECASE):
                u = "https://" + u
            return u

        def _insert_only():
            u = _clean()
            if u:
                self.insert_snippet(f'MO_TRANG_WEB "{u}"\n')
            win.destroy()

        def _open_and_insert():
            u = _clean()
            if u:
                self.insert_snippet(f'MO_TRANG_WEB "{u}"\n')
                webbrowser.open(u)
            win.destroy()

        btns = tk.Frame(win, bg=COLORS["panel"], padx=10, pady=10)
        btns.pack(fill=tk.X)
        make_color_button(btns, "Chỉ chèn vào kịch bản", COLORS["web"], COLORS["web_hover"], _insert_only).pack(side=tk.LEFT, padx=4)
        make_color_button(btns, "Mở ngay & Chèn", COLORS["click"], COLORS["click_hover"], _open_and_insert).pack(side=tk.LEFT, padx=4)
        make_color_button(btns, "Hủy", COLORS["pause"], COLORS["pause_hover"], win.destroy).pack(side=tk.RIGHT, padx=4)

    def new_file(self):
        self.current_file = None
        self.editor.delete("1.0", tk.END)
        self.append_log("Đã tạo kịch bản mới.")

    def open_file(self):
        path = filedialog.askopenfilename(
            title="Mở kịch bản .vmcr",
            filetypes=[("Kịch bản VietMacro", "*.vmcr"), ("Tệp văn bản", "*.txt"), ("Mọi tệp", "*.*")]
        )
        if path:
            with open(path, "r", encoding="utf-8") as f:
                self.editor.delete("1.0", tk.END)
                self.editor.insert("1.0", f.read())
            self.current_file = path
            self.append_log(f"Đã mở tệp: {path}")

    def save_file(self):
        path = self.current_file
        if not path:
            path = filedialog.asksaveasfilename(
                title="Lưu kịch bản .vmcr",
                defaultextension=".vmcr",
                filetypes=[("Kịch bản VietMacro", "*.vmcr"), ("Tệp văn bản", "*.txt")]
            )
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.editor.get("1.0", tk.END))
            self.current_file = path
            self.append_log(f"Đã lưu kịch bản: {path}")

    def toggle_record(self):
        if not mouse or not keyboard:
            messagebox.showwarning("Thiếu thư viện", "Cần cài pynput để ghi chuột/bàn phím: pip install pynput")
            return
        stop_key = hotkey_to_pynput_key(self.settings["hotkeys"].get("stop", "F12")) or keyboard.Key.f12
        if not self.recording:
            self.recording = True
            self.recorded_lines = ["# Kịch bản ghi tự động từ Windows"]
            self.home_menu.entryconfigure(self._idx_rec, label=f"Dừng ghi ({self.settings['hotkeys']['record']})")
            self.set_status("Trạng thái: Đang ghi chuột & phím...")
            self.append_log("Bắt đầu ghi thao tác.")
            self._last_event_time = time.time()

            def on_click(x, y, button, pressed):
                if not self.recording or not pressed:
                    return
                dt = int((time.time() - self._last_event_time) * 1000)
                self._last_event_time = time.time()
                btn_vi = "phai" if str(button).endswith("right") else ("giua" if str(button).endswith("middle") else "trai")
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
                        self.recorded_lines.append(f'GO_VAN_BAN "{ch}" che_do=go_phim')
                except AttributeError:
                    name = str(key).replace("Key.", "").upper()
                    if name not in ("CTRL_L", "CTRL_R", "SHIFT", "SHIFT_R", "ALT_L", "ALT_R"):
                        self.recorded_lines.append(f"NHAN_PHIM {name}")

            self._mouse_listener = mouse.Listener(on_click=on_click)
            self._key_listener = keyboard.Listener(on_press=on_press)
            self._mouse_listener.start()
            self._key_listener.start()
        else:
            self.recording = False
            self.home_menu.entryconfigure(self._idx_rec, label=f"Ghi thao tác ({self.settings['hotkeys']['record']})")
            if self._mouse_listener:
                self._mouse_listener.stop()
            if self._key_listener:
                self._key_listener.stop()
            self.editor.insert(tk.END, "\n" + "\n".join(self.recorded_lines) + "\n")
            self.set_status("Trạng thái: Sẵn sàng")
            self.append_log("Đã dừng ghi và chèn các bước vào kịch bản.")

    def play_script(self):
        if self.recording:
            self.toggle_record()
        text = self.editor.get("1.0", tk.END)
        repeat_val = self.settings["repeat"] or "1"
        speed_val = self.settings["speed"] or "1.0"
        self.append_log(f"Bắt đầu chạy kịch bản (lặp={repeat_val}, tốc độ={speed_val}x)...")
        threading.Thread(
            target=self.engine.run_script,
            args=(text, repeat_val, speed_val),
            daemon=True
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
    app = VietMacroWindowsApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
