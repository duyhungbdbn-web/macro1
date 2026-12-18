import os
import re
import sys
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
    from pynput import mouse, keyboard
except Exception:
    mouse = None
    keyboard = None


DEFAULT_SCRIPT = """# Kịch bản mẫu VietMacro Studio cho Windows (v4.4)
# Mẹo: Bấm nút "Chuyển cửa sổ" để chọn nhanh các thư mục/file đang mở sẵn!
# Ví dụ quy trình copy-paste giữa 2 thư mục đang hoạt động:
# CHUYEN_CUA_SO "ThuMucNguon"
# CHO 500
# TO_HOP_PHIM "ctrl+a" lap=1 cho_sau_ms=200
# TO_HOP_PHIM "ctrl+c" lap=1 cho_sau_ms=300
# CHUYEN_CUA_SO "ThuMucDich"
# CHO 500
# TO_HOP_PHIM "ctrl+v" lap=1 cho_sau_ms=500
GHI_LOG "San sang chay kich ban v4.4."
"""


def list_open_windows():
    """Lấy danh sách tiêu đề các cửa sổ đang mở trên Windows bằng ctypes (không cần cài thêm thư viện)."""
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
    """Tìm và đưa cửa sổ đang mở có tiêu đề khớp query_title lên phía trước."""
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

    # Nếu cửa sổ đang bị thu nhỏ xuống taskbar (SW_RESTORE = 9)
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    else:
        user32.ShowWindow(hwnd, 5)  # SW_SHOW

    # Mẹo vượt chặn focus của Windows: nhấp nhẹ phím Alt ảo trước SetForegroundWindow
    user32.keybd_event(0x12, 0, 0, 0)  # Alt down
    user32.SetForegroundWindow(hwnd)
    user32.keybd_event(0x12, 0, 2, 0)  # Alt up
    return True, found["title"]


class MacroEngine:
    def __init__(self, log_callback, status_callback, on_finish_callback):
        self.log = log_callback
        self.set_status = status_callback
        self.on_finish = on_finish_callback
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.pause_event.set()
        self.variables = {}

    def stop(self):
        self.stop_event.set()
        self.pause_event.set()

    def toggle_pause(self):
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
            self.log(f"[LỖI] Không tìm thấy tệp ảnh mẫu: {img_path}")
            return None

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
        self.variables = {}
        speed = max(0.1, float(speed))
        lines = []
        for ln in script_text.splitlines():
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            lines.append(self._normalize_line(s))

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
                for idx, line in enumerate(lines, start=1):
                    if self.stop_event.is_set():
                        break
                    self.pause_event.wait()
                    if self.stop_event.is_set():
                        break

                    if line == "KET_THUC_LAP":
                        continue

                    self._execute_line(idx, line, speed)

            if self.stop_event.is_set():
                self.set_status("Trạng thái: Đã dừng bởi người dùng")
                self.log("Kịch bản đã dừng.")
            else:
                self.set_status("Trạng thái: Hoàn tất")
                self.log("Hoàn tất thực thi kịch bản.")
        except Exception as exc:
            self.set_status("Trạng thái: Lỗi thực thi")
            self.log(f"Lỗi tại kịch bản: {exc}")
        finally:
            self.on_finish()

    def _execute_line(self, line_no, line, speed):
        parts = re.findall(r'"[^"]*"|\S+', line)
        if not parts:
            return
        cmd = parts[0].upper()
        rest = parts[1:]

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
                try:
                    self._open_windows_target(fallback_path)
                    self._wait_interruptible(1.0)
                    activate_window_by_title(target_title)
                except Exception as exc:
                    self.log(f"[LỖI] Không mở được đường dẫn dự phòng: {exc}")
            else:
                self.log(f"[Dòng {line_no}] KHÔNG tìm thấy cửa sổ đang mở nào chứa: '{target_title}'")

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
                self.log(f"[Dòng {line_no}] KHÔNG thấy hình: {img_path}")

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
                self.log(f"[Dòng {line_no}] KHÔNG thấy hình: {img_path}")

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
        self.root.title("VietMacro Studio v4.4 - Phần Mềm Tự Động Hóa Trên Windows")
        self.root.geometry("1160x700")
        self.current_file = None
        self.recording = False
        self.recorded_lines = []
        self._mouse_listener = None
        self._key_listener = None

        self.engine = MacroEngine(
            log_callback=self.append_log,
            status_callback=self.set_status,
            on_finish_callback=self._on_run_finished
        )

        self._build_ui()
        self._bind_shortcuts()
        self.editor.insert("1.0", DEFAULT_SCRIPT)

    def _get_cursor_xy(self):
        if pyautogui:
            pt = pyautogui.position()
            return int(pt.x), int(pt.y)
        x = self.root.winfo_pointerx()
        y = self.root.winfo_pointery()
        return int(x), int(y)

    def capture_point_with_hotkey(self, on_captured, hotkey_label="F9"):
        picker = tk.Toplevel(self.root)
        picker.title(f"Bắt tọa độ nhấp chuột (Phím tắt: {hotkey_label})")
        picker.geometry("420x195")
        picker.attributes("-topmost", True)
        picker.transient(self.root)

        coord_var = tk.StringVar(value="X: 0 | Y: 0")
        done = {"value": False}
        listener_holder = {"kb": None}

        ttk.Label(
            picker,
            text=f"1. Di chuyển con trỏ chuột đến vị trí cần nhấn.\n2. Nhấn phím [{hotkey_label}] (hoặc bấm nút chốt bên dưới).",
            padding=(12, 10, 12, 4)
        ).pack(anchor=tk.W)

        ttk.Label(picker, textvariable=coord_var, font=("Consolas", 14, "bold"), padding=(12, 4)).pack(anchor=tk.W)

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

        def _on_key_press(key):
            if done["value"]:
                return False
            if key == keyboard.Key.f9:
                cx, cy = self._get_cursor_xy()
                self.root.after(0, lambda: _finish_pick(cx, cy))
                return False
            if key == keyboard.Key.esc:
                done["value"] = True
                self.root.after(0, lambda: picker.destroy() if picker.winfo_exists() else None)
                return False

        if keyboard:
            kb_listener = keyboard.Listener(on_press=_on_key_press)
            listener_holder["kb"] = kb_listener
            kb_listener.start()

        picker.bind("<F9>", lambda e: _finish_pick(*self._get_cursor_xy()))
        picker.bind("<Escape>", lambda e: picker.destroy())

        def _on_close():
            done["value"] = True
            if listener_holder["kb"]:
                try:
                    listener_holder["kb"].stop()
                except Exception:
                    pass
            picker.destroy()

        picker.protocol("WM_DELETE_WINDOW", _on_close)

        btns = ttk.Frame(picker, padding=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Button(btns, text=f"Chốt tọa độ ({hotkey_label})", command=lambda: _finish_pick(*self._get_cursor_xy())).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Hủy (Esc)", command=_on_close).pack(side=tk.RIGHT, padx=4)

        _update_live()

    def open_click_builder_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Công cụ Nhấp chuột (Phím tắt bắt vị trí: F9)")
        win.geometry("460x235")
        win.transient(self.root)
        win.grab_set()

        x_var = tk.StringVar(value="500")
        y_var = tk.StringVar(value="500")
        btn_var = tk.StringVar(value="trai")
        click_type_var = tk.StringVar(value="don")

        row1 = ttk.Frame(win, padding=(12, 12, 12, 6))
        row1.pack(fill=tk.X)
        ttk.Label(row1, text="Tọa độ X:").pack(side=tk.LEFT)
        ttk.Entry(row1, textvariable=x_var, width=8).pack(side=tk.LEFT, padx=(4, 14))
        ttk.Label(row1, text="Tọa độ Y:").pack(side=tk.LEFT)
        ttk.Entry(row1, textvariable=y_var, width=8).pack(side=tk.LEFT, padx=(4, 12))

        def _start_pick():
            win.withdraw()
            def _after_pick(cx, cy):
                if win.winfo_exists():
                    x_var.set(str(cx))
                    y_var.set(str(cy))
                    win.deiconify()
                    win.lift()
                    self.append_log(f"Đã bắt vị trí nhấp chuột bằng phím tắt F9: X={cx}, Y={cy}")
            self.capture_point_with_hotkey(_after_pick, hotkey_label="F9")

        ttk.Button(row1, text="Lấy vị trí (F9)", command=_start_pick).pack(side=tk.LEFT)

        row2 = ttk.Frame(win, padding=(12, 6, 12, 6))
        row2.pack(fill=tk.X)
        ttk.Label(row2, text="Nút chuột:").pack(side=tk.LEFT)
        ttk.Combobox(row2, textvariable=btn_var, values=["trai", "phai", "giua"], width=8, state="readonly").pack(side=tk.LEFT, padx=(4, 16))
        ttk.Label(row2, text="Kiểu nhấp:").pack(side=tk.LEFT)
        ttk.Combobox(row2, textvariable=click_type_var, values=["don", "dup"], width=8, state="readonly").pack(side=tk.LEFT, padx=4)

        ttk.Label(
            win,
            text='Mẹo: Bấm "Lấy vị trí (F9)", đưa chuột vào đúng chỗ cần nhấn rồi bấm F9.',
            foreground="#444444",
            padding=(12, 4)
        ).pack(anchor=tk.W)

        def _insert_click():
            xv = x_var.get().strip() or "0"
            yv = y_var.get().strip() or "0"
            line = f"NHAP_CHUOT x={xv} y={yv} nut={btn_var.get()} kieu={click_type_var.get()}\n"
            self.insert_snippet(line)
            self.append_log(f"Đã chèn lệnh nhấp chuột tại ({xv}, {yv})")
            win.destroy()

        btns = ttk.Frame(win, padding=12)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Button(btns, text="Chèn lệnh vào kịch bản", command=_insert_click).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Hủy", command=win.destroy).pack(side=tk.RIGHT, padx=4)

    def open_keyboard_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Công cụ Bàn phím (Gõ chữ / Kết hợp phím / Phím đơn)")
        win.geometry("565x395")
        win.transient(self.root)
        win.grab_set()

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

        ttk.Radiobutton(mode_box, text="Kết hợp các nút (Tổ hợp phím)", variable=mode_var, value="combo").pack(side=tk.LEFT, padx=(0, 14))
        ttk.Radiobutton(mode_box, text="Gõ chữ / Thêm trường dữ liệu", variable=mode_var, value="text").pack(side=tk.LEFT, padx=(0, 14))
        ttk.Radiobutton(mode_box, text="Bấm 1 phím đơn", variable=mode_var, value="key").pack(side=tk.LEFT)

        combo_box = ttk.Labelframe(win, text="2. Thiết lập kết hợp các nút (ví dụ: Ctrl + S, Ctrl + Shift + S, Ctrl + V)", padding=10)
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

        text_box = ttk.Labelframe(win, text="3. Gõ chữ / Nhập trường dữ liệu (dùng \\n để xuống dòng, \\t để sang Tab)", padding=10)
        text_box.pack(fill=tk.X, padx=12, pady=4)

        t_row1 = ttk.Frame(text_box)
        t_row1.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(t_row1, text="Nội dung:").pack(side=tk.LEFT)
        ttk.Entry(t_row1, textvariable=text_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)

        t_row2 = ttk.Frame(text_box)
        t_row2.pack(fill=tk.X)
        ttk.Label(t_row2, text="Cách nhập:").pack(side=tk.LEFT)
        ttk.Combobox(
            t_row2,
            textvariable=type_mode_var,
            values=["dan_clipboard", "go_phim"],
            width=16,
            state="readonly"
        ).pack(side=tk.LEFT, padx=6)
        ttk.Label(t_row2, text="(dan_clipboard: hỗ trợ tiếng Việt có dấu)", foreground="#444444").pack(side=tk.LEFT)

        extra_box = ttk.Frame(win, padding=(12, 6, 12, 4))
        extra_box.pack(fill=tk.X)

        ttk.Label(extra_box, text="Phím đơn:").pack(side=tk.LEFT)
        single_keys = [
            "enter", "tab", "escape", "space", "backspace", "delete",
            "home", "end", "pageup", "pagedown", "up", "down", "left", "right",
            "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12"
        ]
        ttk.Combobox(extra_box, textvariable=single_key_var, values=single_keys, width=11).pack(side=tk.LEFT, padx=(4, 14))

        ttk.Label(extra_box, text="Số lần lặp:").pack(side=tk.LEFT)
        ttk.Entry(extra_box, textvariable=repeat_var, width=6).pack(side=tk.LEFT, padx=(4, 14))

        ttk.Label(extra_box, text="Chờ sau (ms):").pack(side=tk.LEFT)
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
                log_msg = f"Đã chèn tổ hợp phím: {combo_str}"
            elif m == "text":
                raw_t = text_var.get().replace('"', '\\"')
                line = f'GO_VAN_BAN "{raw_t}" che_do={type_mode_var.get()}{suffix}\n'
                log_msg = f"Đã chèn lệnh gõ chữ ({type_mode_var.get()})"
            else:
                sk = single_key_var.get().strip().lower() or "enter"
                line = f"NHAN_PHIM {sk}{suffix}\n"
                log_msg = f"Đã chèn phím đơn: {sk}"

            self.insert_snippet(line)
            self.append_log(log_msg)
            win.destroy()

        btns = ttk.Frame(win, padding=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Button(btns, text="Chèn vào kịch bản", command=_insert_keyboard_cmd).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Hủy", command=win.destroy).pack(side=tk.RIGHT, padx=4)

    def open_active_window_dialog(self):
        """Hộp thoại chọn và chuyển qua lại giữa các thư mục/cửa sổ đang mở."""
        win = tk.Toplevel(self.root)
        win.title("Chuyển giữa các thư mục / cửa sổ đang mở")
        win.geometry("560x390")
        win.transient(self.root)
        win.grab_set()

        ttk.Label(
            win,
            text="Chọn thư mục hoặc cửa sổ đang mở trên Windows để đưa lên phía trước (tiện copy/paste):",
            padding=(12, 10, 12, 4)
        ).pack(anchor=tk.W)

        list_frame = ttk.Frame(win, padding=(12, 4))
        list_frame.pack(fill=tk.BOTH, expand=True)

        scrollbar = ttk.Scrollbar(list_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        listbox = tk.Listbox(list_frame, font=("Segoe UI", 10), yscrollcommand=scrollbar.set, height=10)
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

        def _on_select(event):
            sel = listbox.curselection()
            if sel:
                selected_var.set(listbox.get(sel[0]))

        listbox.bind("<<ListboxSelect>>", _on_select)

        edit_box = ttk.Frame(win, padding=(12, 6, 12, 2))
        edit_box.pack(fill=tk.X)
        ttk.Label(edit_box, text="Tên cửa sổ:").pack(side=tk.LEFT)
        ttk.Entry(edit_box, textvariable=selected_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)
        ttk.Button(edit_box, text="Làm mới", command=_refresh_list).pack(side=tk.RIGHT)

        opt_box = ttk.Frame(win, padding=(12, 4, 12, 2))
        opt_box.pack(fill=tk.X)
        ttk.Label(opt_box, text="Chờ sau khi chuyển (ms):").pack(side=tk.LEFT)
        ttk.Entry(opt_box, textvariable=wait_var, width=8).pack(side=tk.LEFT, padx=(6, 14))

        fb_box = ttk.Frame(win, padding=(12, 4, 12, 6))
        fb_box.pack(fill=tk.X)
        ttk.Label(fb_box, text="Đường dẫn dự phòng (tùy chọn):").pack(side=tk.LEFT)
        ttk.Entry(fb_box, textvariable=fallback_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=6)

        def _browse_fallback():
            chosen = filedialog.askdirectory(title="Chọn thư mục dự phòng nếu cửa sổ bị đóng")
            if chosen:
                fallback_var.set(os.path.normpath(chosen))

        ttk.Button(fb_box, text="Duyệt...", command=_browse_fallback).pack(side=tk.RIGHT)

        def _build_line():
            title = selected_var.get().strip().replace('"', "")
            if not title:
                messagebox.showwarning("Chưa chọn cửa sổ", "Vui lòng chọn một cửa sổ trong danh sách hoặc nhập tên cửa sổ.")
                return None
            wait_ms = wait_var.get().strip() or "300"
            fb = fallback_var.get().strip().strip('"')
            extra = f' duong_dan="{fb}"' if fb else ""
            return f'CHUYEN_CUA_SO "{title}"{extra} cho_sau_ms={wait_ms}\n'

        def _insert_only():
            line = _build_line()
            if line:
                self.insert_snippet(line)
                self.append_log(f"Đã chèn lệnh chuyển cửa sổ: {selected_var.get().strip()}")
                win.destroy()

        def _focus_and_insert():
            line = _build_line()
            if line:
                title = selected_var.get().strip()
                self.insert_snippet(line)
                ok, matched = activate_window_by_title(title)
                if ok:
                    self.append_log(f"Đã chuyển sang '{matched}' và chèn lệnh.")
                else:
                    self.append_log(f"Đã chèn lệnh nhưng không đưa được '{title}' lên trước.")
                win.destroy()

        btns = ttk.Frame(win, padding=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Button(btns, text="Chỉ chèn vào kịch bản", command=_insert_only).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Chuyển ngay & Chèn lệnh", command=_focus_and_insert).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Hủy", command=win.destroy).pack(side=tk.RIGHT, padx=4)

        _refresh_list()

    def _build_ui(self):
        top = ttk.Frame(self.root, padding=8)
        top.pack(fill=tk.X)

        home_btn = ttk.Menubutton(top, text="Hôm ▾")
        home_menu = tk.Menu(home_btn, tearoff=0)
        home_menu.add_command(label="Mới (Ctrl+N)", command=self.new_file)
        home_menu.add_command(label="Mở (Ctrl+O)", command=self.open_file)
        home_menu.add_command(label="Lưu (Ctrl+S)", command=self.save_file)
        home_menu.add_separator()
        self._rec_menu_idx = home_menu.index(tk.END) + 1
        home_menu.add_command(label="Ghi thao tác (Ctrl+Q)", command=self.toggle_record)
        home_menu.add_command(label="Phát kịch bản (Ctrl+P)", command=self.play_script)
        home_btn["menu"] = home_menu
        home_btn.pack(side=tk.LEFT, padx=(0, 4))
        self.home_menu = home_menu

        self.btn_pause = ttk.Button(top, text="Tạm dừng", command=self.toggle_pause)
        self.btn_pause.pack(side=tk.LEFT, padx=2)

        ttk.Button(top, text="Dừng (F12)", command=self.stop_script).pack(side=tk.LEFT, padx=2)

        ttk.Separator(top, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)

        ttk.Button(top, text="Nhấp chuột (F9)", command=self.open_click_builder_dialog).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Bàn phím", command=self.open_keyboard_dialog).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Chuyển cửa sổ", command=self.open_active_window_dialog).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Mở file", command=self.open_file_target_dialog).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Mở link web", command=self.insert_or_open_web).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Tìm hình ảnh", command=self.open_image_search_dialog).pack(side=tk.LEFT, padx=2)

        opts = ttk.Frame(self.root, padding=(8, 0, 8, 6))
        opts.pack(fill=tk.X)

        ttk.Label(opts, text="Số lần lặp (0 = vô hạn):").pack(side=tk.LEFT)
        self.repeat_var = tk.StringVar(value="1")
        ttk.Entry(opts, textvariable=self.repeat_var, width=6).pack(side=tk.LEFT, padx=(4, 14))

        ttk.Label(opts, text="Tốc độ:").pack(side=tk.LEFT)
        self.speed_var = tk.StringVar(value="1.0")
        ttk.Combobox(opts, textvariable=self.speed_var, values=["0.5", "1.0", "1.5", "2.0"], width=6, state="readonly").pack(side=tk.LEFT, padx=(4, 14))

        ttk.Button(opts, text="+ Chờ 500ms", command=lambda: self.insert_snippet("CHO 500\n")).pack(side=tk.LEFT, padx=2)

        paned = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)

        ed_frame = ttk.Labelframe(paned, text="Trình soạn thảo kịch bản (.vmcr)", padding=4)
        self.editor = scrolledtext.ScrolledText(ed_frame, height=18, font=("Consolas", 11), undo=True)
        self.editor.pack(fill=tk.BOTH, expand=True)
        paned.add(ed_frame, weight=3)

        log_frame = ttk.Labelframe(paned, text="Nhật ký thực thi", padding=4)
        self.log_box = scrolledtext.ScrolledText(log_frame, height=8, font=("Consolas", 10), state=tk.DISABLED)
        self.log_box.pack(fill=tk.BOTH, expand=True)
        paned.add(log_frame, weight=1)

        self.status_var = tk.StringVar(value="Trạng thái: Sẵn sàng | Bắt vị trí nhấp: F9 | Dừng khẩn cấp: F12")
        status_bar = ttk.Label(self.root, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W, padding=(8, 4))
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)

    def _bind_shortcuts(self):
        self.root.bind("<Control-n>", lambda e: self.new_file())
        self.root.bind("<Control-N>", lambda e: self.new_file())
        self.root.bind("<Control-o>", lambda e: self.open_file())
        self.root.bind("<Control-O>", lambda e: self.open_file())
        self.root.bind("<Control-s>", lambda e: self.save_file())
        self.root.bind("<Control-S>", lambda e: self.save_file())
        self.root.bind("<Control-q>", lambda e: self.toggle_record())
        self.root.bind("<Control-Q>", lambda e: self.toggle_record())
        self.root.bind("<Control-p>", lambda e: self.play_script())
        self.root.bind("<Control-P>", lambda e: self.play_script())
        self.root.bind("<F9>", lambda e: self.open_click_builder_dialog())
        self.root.bind("<F12>", lambda e: self.stop_script())

    def set_status(self, text):
        self.root.after(0, lambda: self.status_var.set(f"{text} | Bắt vị trí: F9 | Dừng khẩn cấp: F12"))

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

        ttk.Label(win, text="Chọn hoặc nhập đường dẫn file (tài liệu, bảng tính, ảnh, .exe...):").pack(anchor=tk.W, padx=12, pady=(12, 4))
        row = ttk.Frame(win)
        row.pack(fill=tk.X, padx=12, pady=4)
        file_var = tk.StringVar()
        entry = ttk.Entry(row, textvariable=file_var)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        entry.focus_set()

        def _browse_file():
            chosen = filedialog.askopenfilename(
                title="Chọn file cần mở",
                filetypes=[
                    ("Tất cả file phổ biến", "*.xlsx;*.xls;*.csv;*.docx;*.doc;*.pdf;*.txt;*.png;*.jpg;*.exe;*.bat"),
                    ("Mọi tệp", "*.*")
                ]
            )
            if chosen:
                file_var.set(os.path.normpath(chosen))

        ttk.Button(row, text="Chọn file...", command=_browse_file).pack(side=tk.RIGHT)

        def _get_clean_file():
            return os.path.normpath(file_var.get().strip().strip('"'))

        def _insert_only():
            p = _get_clean_file()
            if p:
                self.insert_snippet(f'MO_TEP "{p}"\n')
                self.append_log(f"Đã chèn lệnh mở file: {p}")
            win.destroy()

        def _open_and_insert():
            p = _get_clean_file()
            if p:
                self.insert_snippet(f'MO_TEP "{p}"\n')
                try:
                    self.engine._open_windows_target(p)
                    self.append_log(f"Đã mở file và chèn lệnh: {p}")
                except Exception as exc:
                    self.append_log(f"Đã chèn lệnh nhưng không mở được ngay: {exc}")
            win.destroy()

        btns = ttk.Frame(win, padding=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Button(btns, text="Chỉ chèn vào kịch bản", command=_insert_only).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Mở ngay & Chèn lệnh", command=_open_and_insert).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Hủy", command=win.destroy).pack(side=tk.RIGHT, padx=4)

    def open_image_search_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Tìm kiếm theo hình ảnh")
        win.geometry("540x375")
        win.transient(self.root)
        win.grab_set()

        pad = {"padx": 12, "pady": 4}

        ttk.Label(win, text="1. Chọn ảnh mẫu cần tìm (.png / .jpg):").pack(anchor=tk.W, **pad)
        img_frame = ttk.Frame(win)
        img_frame.pack(fill=tk.X, padx=12)
        img_var = tk.StringVar()
        ttk.Entry(img_frame, textvariable=img_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        def _browse_img():
            p = filedialog.askopenfilename(
                title="Chọn ảnh mẫu",
                filetypes=[("Tệp hình ảnh", "*.png;*.jpg;*.jpeg;*.bmp"), ("Mọi tệp", "*.*")]
            )
            if p:
                img_var.set(os.path.normpath(p))

        ttk.Button(img_frame, text="Chọn ảnh...", command=_browse_img).pack(side=tk.RIGHT)

        opt_frame = ttk.Frame(win)
        opt_frame.pack(fill=tk.X, padx=12, pady=6)
        ttk.Label(opt_frame, text="Chờ tối đa (ms):").pack(side=tk.LEFT)
        timeout_var = tk.StringVar(value="5000")
        ttk.Entry(opt_frame, textvariable=timeout_var, width=8).pack(side=tk.LEFT, padx=(4, 16))
        ttk.Label(opt_frame, text="Độ khớp (0.5 - 1.0):").pack(side=tk.LEFT)
        conf_var = tk.StringVar(value="0.8")
        ttk.Entry(opt_frame, textvariable=conf_var, width=6).pack(side=tk.LEFT, padx=4)

        ttk.Label(win, text="2. Khi TÌM THẤY hình ảnh, thực hiện:").pack(anchor=tk.W, **pad)
        action_var = tk.StringVar(value="click")

        rb1 = ttk.Radiobutton(win, text="Click chuột vào vị trí chỉ định (bỏ trống X/Y để click ngay giữa hình)", variable=action_var, value="click")
        rb1.pack(anchor=tk.W, padx=20)
        xy_frame = ttk.Frame(win)
        xy_frame.pack(fill=tk.X, padx=36, pady=4)
        ttk.Label(xy_frame, text="Tọa độ X:").pack(side=tk.LEFT)
        x_var = tk.StringVar()
        ttk.Entry(xy_frame, textvariable=x_var, width=8).pack(side=tk.LEFT, padx=(4, 10))
        ttk.Label(xy_frame, text="Tọa độ Y:").pack(side=tk.LEFT)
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
            self.capture_point_with_hotkey(_done_xy, hotkey_label="F9")

        ttk.Button(xy_frame, text="Lấy vị trí (F9)", command=_pick_click_xy).pack(side=tk.LEFT)

        rb2 = ttk.Radiobutton(win, text="Mở một tab trình duyệt mới (để trống link nếu chỉ muốn mở tab trắng Ctrl+T)", variable=action_var, value="tab")
        rb2.pack(anchor=tk.W, padx=20, pady=(8, 2))
        url_frame = ttk.Frame(win)
        url_frame.pack(fill=tk.X, padx=36, pady=4)
        ttk.Label(url_frame, text="Link web:").pack(side=tk.LEFT)
        url_var = tk.StringVar(value="https://www.google.com")
        ttk.Entry(url_frame, textvariable=url_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)

        def _insert_cmd():
            img_p = img_var.get().strip()
            if not img_p:
                messagebox.showwarning("Thiếu ảnh mẫu", "Vui lòng chọn tệp ảnh mẫu cần tìm.")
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

        btns = ttk.Frame(win, padding=12)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Button(btns, text="Chèn vào kịch bản", command=_insert_cmd).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Hủy", command=win.destroy).pack(side=tk.RIGHT, padx=4)

    def insert_or_open_web(self):
        win = tk.Toplevel(self.root)
        win.title("Mở / Chèn đường link web")
        win.geometry("440x150")
        win.transient(self.root)
        win.grab_set()

        ttk.Label(win, text="Nhập đường link trang web (ví dụ: https://google.com):").pack(anchor=tk.W, padx=12, pady=(12, 4))
        url_var = tk.StringVar(value="https://www.google.com")
        entry = ttk.Entry(win, textvariable=url_var, width=52)
        entry.pack(padx=12, pady=4, fill=tk.X)
        entry.focus_set()
        entry.select_range(0, tk.END)

        def _get_clean_url():
            u = url_var.get().strip()
            if u and not re.match(r"^https?://", u, flags=re.IGNORECASE):
                u = "https://" + u
            return u

        def _insert_only():
            u = _get_clean_url()
            if u:
                self.insert_snippet(f'MO_TRANG_WEB "{u}"\n')
                self.append_log(f"Đã chèn lệnh mở web: {u}")
            win.destroy()

        def _open_and_insert():
            u = _get_clean_url()
            if u:
                self.insert_snippet(f'MO_TRANG_WEB "{u}"\n')
                webbrowser.open(u)
                self.append_log(f"Đã mở link web và chèn lệnh: {u}")
            win.destroy()

        btns = ttk.Frame(win, padding=10)
        btns.pack(fill=tk.X)
        ttk.Button(btns, text="Chỉ chèn vào kịch bản", command=_insert_only).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Mở ngay & Chèn lệnh", command=_open_and_insert).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Hủy", command=win.destroy).pack(side=tk.RIGHT, padx=4)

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
        if not self.recording:
            self.recording = True
            self.recorded_lines = ["# Kịch bản ghi tự động từ Windows"]
            self.home_menu.entryconfigure(self._rec_menu_idx, label="Dừng ghi (Ctrl+Q)")
            self.set_status("Trạng thái: Đang ghi chuột & phím...")
            self.append_log("Bắt đầu ghi thao tác. Nhấn Ctrl+Q để dừng.")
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
                if key == keyboard.Key.f12:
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
            self.home_menu.entryconfigure(self._rec_menu_idx, label="Ghi thao tác (Ctrl+Q)")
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
        repeat_val = self.repeat_var.get().strip() or "1"
        speed_val = self.speed_var.get().strip() or "1.0"
        self.append_log("Bắt đầu chạy kịch bản...")
        threading.Thread(
            target=self.engine.run_script,
            args=(text, repeat_val, speed_val),
            daemon=True
        ).start()

    def toggle_pause(self):
        self.engine.toggle_pause()

    def stop_script(self):
        self.engine.stop()

    def _on_run_finished(self):
        pass


def main():
    root = tk.Tk()
    app = VietMacroWindowsApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
