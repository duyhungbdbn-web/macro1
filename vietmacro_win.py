import os
import re
import sys
import time
import threading
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext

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


DEFAULT_SCRIPT = """# Kịch bản mẫu VietMacro Studio cho Windows
MO_THU_MUC "C:\\Users"
CHO 1000
MO_TEP "C:\\Windows\\System32\\calc.exe"
CHO 1000
MO_TRANG_WEB "https://www.google.com"
CHO 1000
# Mẹo: Bấm nút "Nhấp chuột (F9)" trên thanh công cụ, đưa chuột tới chỗ cần nhấn rồi bấm F9 để bắt tọa độ X, Y!
NHAP_CHUOT x=500 y=500 nut=trai kieu=don
GHI_LOG "Da chay xong kich ban mau."
"""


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
            # Hỗ trợ gọi nhanh lệnh/tên tệp trong PATH (ví dụ calc.exe, notepad.exe)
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
            interval = (float(p.get("do_tre_ms", "20")) / 1000.0) / speed
            self.log(f"[Dòng {line_no}] Gõ văn bản ({mode}): {repr(text)}")
            if mode == "dan_clipboard" and sys.platform.startswith("win"):
                import subprocess
                escaped = text.replace("'", "''")
                ps_cmd = f"Set-Clipboard -Value '{escaped}'"
                subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], check=False)
                self._wait_interruptible(0.08)
                if pyautogui:
                    pyautogui.hotkey("ctrl", "v")
            elif pyautogui:
                pyautogui.write(text, interval=interval)

        elif cmd == "NHAN_PHIM":
            key_name = (rest[0] if rest else "enter").lower()
            self.log(f"[Dòng {line_no}] Nhấn phím: {key_name}")
            if pyautogui:
                pyautogui.press(key_name)

        elif cmd == "TO_HOP_PHIM":
            combo = [k.strip().lower() for k in (rest[0] if rest else "").split("+") if k.strip()]
            self.log(f"[Dòng {line_no}] Nhấn tổ hợp phím: {'+'.join(combo)}")
            if pyautogui and combo:
                pyautogui.hotkey(*combo)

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
        self.root.title("VietMacro Studio - Phần Mềm Tự Động Hóa Trên Windows")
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

    def _build_ui(self):
        top = ttk.Frame(self.root, padding=8)
        top.pack(fill=tk.X)

        ttk.Button(top, text="Mới (Ctrl+N)", command=self.new_file).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Mở (Ctrl+O)", command=self.open_file).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Lưu (Ctrl+S)", command=self.save_file).pack(side=tk.LEFT, padx=2)

        ttk.Separator(top, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)

        self.btn_rec = ttk.Button(top, text="Ghi thao tác (Ctrl+Q)", command=self.toggle_record)
        self.btn_rec.pack(side=tk.LEFT, padx=2)

        self.btn_play = ttk.Button(top, text="Phát kịch bản (Ctrl+P)", command=self.play_script)
        self.btn_play.pack(side=tk.LEFT, padx=2)

        self.btn_pause = ttk.Button(top, text="Tạm dừng (Space)", command=self.toggle_pause)
        self.btn_pause.pack(side=tk.LEFT, padx=2)

        ttk.Button(top, text="Dừng (F12)", command=self.stop_script).pack(side=tk.LEFT, padx=2)

        ttk.Separator(top, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)

        ttk.Button(top, text="Nhấp chuột (F9)", command=self.open_click_builder_dialog).pack(side=tk.LEFT, padx=2)
        ttk.Button(top, text="Mở thư mục", command=self.open_folder_dialog).pack(side=tk.LEFT, padx=2)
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
        ttk.Button(opts, text="+ Nhấp chuột", command=self.open_click_builder_dialog).pack(side=tk.LEFT, padx=2)
        ttk.Button(opts, text="+ Gõ chữ", command=lambda: self.insert_snippet('GO_VAN_BAN "Noi dung" che_do=dan_clipboard\n')).pack(side=tk.LEFT, padx=2)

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

    def open_folder_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("Mở / Chèn đường dẫn thư mục")
        win.geometry("490x165")
        win.transient(self.root)
        win.grab_set()

        ttk.Label(win, text="Chọn hoặc nhập đường dẫn thư mục cần mở:").pack(anchor=tk.W, padx=12, pady=(12, 4))
        row = ttk.Frame(win)
        row.pack(fill=tk.X, padx=12, pady=4)
        folder_var = tk.StringVar(value=os.path.expanduser("~"))
        entry = ttk.Entry(row, textvariable=folder_var)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        entry.focus_set()

        def _browse_folder():
            chosen = filedialog.askdirectory(title="Chọn thư mục cần mở", initialdir=folder_var.get() or None)
            if chosen:
                folder_var.set(os.path.normpath(chosen))

        ttk.Button(row, text="Duyệt...", command=_browse_folder).pack(side=tk.RIGHT)

        def _get_clean_folder():
            return os.path.normpath(folder_var.get().strip().strip('"'))

        def _insert_only():
            p = _get_clean_folder()
            if p:
                self.insert_snippet(f'MO_THU_MUC "{p}"\n')
                self.append_log(f"Đã chèn lệnh mở thư mục: {p}")
            win.destroy()

        def _open_and_insert():
            p = _get_clean_folder()
            if p:
                self.insert_snippet(f'MO_THU_MUC "{p}"\n')
                try:
                    self.engine._open_windows_target(p)
                    self.append_log(f"Đã mở thư mục và chèn lệnh: {p}")
                except Exception as exc:
                    self.append_log(f"Đã chèn lệnh nhưng không mở được ngay: {exc}")
            win.destroy()

        btns = ttk.Frame(win, padding=10)
        btns.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Button(btns, text="Chỉ chèn vào kịch bản", command=_insert_only).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Mở ngay & Chèn lệnh", command=_open_and_insert).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Hủy", command=win.destroy).pack(side=tk.RIGHT, padx=4)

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
            self.btn_rec.configure(text="Dừng ghi (Ctrl+Q)")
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
            self.btn_rec.configure(text="Ghi thao tác (Ctrl+Q)")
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
