"""Validate explicit screen attachments and offer bounded, reviewable Windows controls."""
from __future__ import annotations

import base64
import binascii
from io import BytesIO
import ctypes
from hashlib import sha256
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
from threading import Event, RLock
import time


KEY_ACTIONS = ("type", "tab", "left", "right", "up", "down", "enter", "escape", "space", "home", "end", "backspace", "delete")
COORD_ACTIONS = ("click", "move", "scroll-up", "scroll-down", "wait-color")


def validate_image(image: str) -> None:
    if not isinstance(image, str) or len(image) > 120_000 or not image.startswith("data:image/jpeg;base64,"):
        raise ValueError("Attach one JPEG screen frame below 90 KB.")
    try:
        payload = base64.b64decode(image.split(",", 1)[1], validate=True)
    except (IndexError, binascii.Error):
        raise ValueError("Invalid screen attachment.") from None
    if not payload.startswith(b"\xff\xd8") or not payload.endswith(b"\xff\xd9"):
        raise ValueError("Invalid JPEG screen frame.")


class Desktop:
    """Reviewed Windows input, optionally extended to the full visible desktop."""

    def __init__(self, enabled: bool = False, full_computer: bool = False) -> None:
        self.available = enabled and sys.platform == "win32"
        self.full_computer = self.available and full_computer
        self.lock = RLock()
        self.cancel = Event()
        self.running = False
        self.binding = None
        self.target = None
        self.target_meta = None
        self.last_report = None
        self.deadline = 0.0

    def launch(self, app, approved):
        allowed = {"Notepad": "notepad.exe", "Calculator": "calc.exe", "Paint": "mspaint.exe"}
        if not self.available or approved is not True or not isinstance(app, str) or app not in allowed:
            raise ValueError("Choose and confirm an available application.")
        subprocess.Popen([str(Path(os.environ["SystemRoot"]) / "System32" / allowed[app])])
        return {"app": app}

    def _win32(self):
        from ctypes import wintypes

        user = ctypes.WinDLL("user32")
        user.GetForegroundWindow.restype = wintypes.HWND
        user.IsWindow.argtypes = (wintypes.HWND,)
        user.IsWindow.restype = wintypes.BOOL
        user.IsWindowVisible.argtypes = (wintypes.HWND,)
        user.IsWindowVisible.restype = wintypes.BOOL
        user.IsIconic.argtypes = (wintypes.HWND,)
        user.IsIconic.restype = wintypes.BOOL
        user.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
        user.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
        user.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
        user.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
        user.ScreenToClient.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
        user.WindowFromPoint.argtypes = [wintypes.POINT]
        user.WindowFromPoint.restype = wintypes.HWND
        user.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
        user.GetAncestor.restype = wintypes.HWND
        user.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        return user

    @staticmethod
    def _window_title(user, handle) -> str:
        length = user.GetWindowTextLengthW(handle)
        buf = ctypes.create_unicode_buffer(max(1, length + 2))
        user.GetWindowTextW(handle, buf, len(buf))
        return buf.value

    @staticmethod
    def _window_class(user, handle) -> str:
        buf = ctypes.create_unicode_buffer(256)
        user.GetClassNameW(handle, buf, len(buf))
        return buf.value

    def bind(self) -> dict:
        if not self.available:
            raise ValueError("Windows pointer control is disabled.")
        from ctypes import wintypes

        with self.lock:
            time.sleep(3)
            user = self._win32()
            handle = user.GetForegroundWindow()
            if not handle or not user.IsWindow(handle) or not user.IsWindowVisible(handle) or user.IsIconic(handle):
                raise ValueError("Choose a visible, non-minimized foreground application window.")
            title = self._window_title(user, handle)
            if not title:
                raise ValueError("Choose a foreground application window.")
            region = wintypes.RECT()
            if not user.GetClientRect(handle, ctypes.byref(region)) or region.right <= 0 or region.bottom <= 0:
                raise ValueError("Selected window has no visible client area.")
            process = wintypes.DWORD()
            user.GetWindowThreadProcessId(handle, ctypes.byref(process))
            class_name = self._window_class(user, handle)
            self.target = (handle, process.value, title)
            self.target_meta = {
                "handle": handle,
                "class_name": class_name,
                "width": region.right,
                "height": region.bottom,
            }
            self.binding = secrets.token_hex(16)
            return {
                "title": title,
                "binding": self.binding,
                "width": region.right,
                "height": region.bottom,
                "class_name": class_name,
            }

    def _validate_target(self, user, require_size: bool = False):
        from ctypes import wintypes

        if not self.target:
            raise ValueError("Choose a foreground window before clicking.")
        handle, process_id, title = self.target[:3]
        if not user.IsWindow(handle) or not user.IsWindowVisible(handle):
            raise ValueError("The selected window closed or became hidden.")
        if user.IsIconic(handle):
            raise ValueError("The selected window is minimized.")
        if user.GetForegroundWindow() != handle:
            raise ValueError("The selected window is no longer in the foreground.")
        process = wintypes.DWORD()
        user.GetWindowThreadProcessId(handle, ctypes.byref(process))
        region = wintypes.RECT()
        if process.value != process_id or not user.GetClientRect(handle, ctypes.byref(region)) or region.right <= 0 or region.bottom <= 0:
            raise ValueError("The selected window changed.")
        if self._window_title(user, handle) != title:
            raise ValueError("Window title changed. Bind it again.")
        meta = self.target_meta
        if meta and meta.get("handle") == handle:
            if meta.get("class_name") and self._window_class(user, handle) != meta["class_name"]:
                raise ValueError("Window class changed. Bind it again.")
            if require_size and (region.right, region.bottom) != (meta.get("width"), meta.get("height")):
                raise ValueError("Window size changed since binding. Bind it again.")
        return handle, process_id, title, region

    def _keyboard(self, user, handle, action, text):
        from ctypes import wintypes as w

        class Info(ctypes.Structure):
            _fields_ = [("size", w.DWORD), ("flags", w.DWORD), ("active", w.HWND),
                        ("focus", w.HWND), ("other", w.HWND * 4), ("caret", w.RECT)]

        info = Info()
        info.size = ctypes.sizeof(info)
        if not user.GetGUIThreadInfo(0, ctypes.byref(info)) or info.active != handle or not info.focus:
            raise ValueError("Select an editable control in the chosen window.")
        if user.GetAncestor(info.focus, 2) != handle:
            raise ValueError("Focus moved outside the chosen window.")
        if action == "type":
            raw = text.encode("utf-16-le")
            messages = [(0x102, int.from_bytes(raw[i:i + 2], "little"), 1) for i in range(0, len(raw), 2)]
        else:
            vk = {"tab": 9, "left": 37, "up": 38, "right": 39, "down": 40, "enter": 13, "escape": 27,
                  "space": 32, "home": 36, "end": 35, "backspace": 8, "delete": 46}[action]
            messages = [(0x100, vk, 1), (0x101, vk, 0xC0000001)]
        for kind, value, flags in messages:
            if user.GetForegroundWindow() != handle or not user.PostMessageW(info.focus, kind, value, flags):
                raise ValueError("Input interrupted. Inspect the target before retrying.")

    def click(self, x: int, y: int, approved: bool, action: str = "click", text: str = "") -> dict:
        if not self.available or approved is not True:
            raise ValueError("Confirm the local pointer action.")
        if type(x) is not int or type(y) is not int or not 0 <= x <= 32767 or not 0 <= y <= 32767:
            raise ValueError("Enter valid coordinates relative to the selected window.")
        if action != "wait-color" and action not in ("click", "move", "scroll-up", "scroll-down", *KEY_ACTIONS):
            raise ValueError("Choose a supported pointer action.")
        if action == "type" and (not isinstance(text, str) or not 1 <= len(text) <= 256 or not text.isprintable()):
            raise ValueError("Use 1–256 printable characters without line breaks.")
        from ctypes import wintypes

        with self.lock:
            if self.full_computer:
                return self._global_click(x, y, action, text)
            if not self.target:
                raise ValueError("Choose a foreground window before clicking.")
            if not self.running:
                if action == "wait-color":
                    raise ValueError("Use a workflow.")
                time.sleep(3)
            user = self._win32()
            handle, _, title, region = self._validate_target(user, require_size=action in COORD_ACTIONS)
            if action in KEY_ACTIONS:
                self._keyboard(user, handle, action, text)
                return {"title": title, "action": action}
            if not 0 <= x < region.right or not 0 <= y < region.bottom:
                raise ValueError("Coordinates fall outside the selected window.")
            point = wintypes.POINT(x, y)
            if not user.ClientToScreen(handle, ctypes.byref(point)):
                raise ValueError("Invalid target.")
            if action == "wait-color":
                return self._color(user, handle, point, text)
            if not user.SetCursorPos(point.x, point.y):
                raise ValueError("Windows refused the pointer move.")
            # Adapted from Opensky app/input-guard.js. Never click a near miss.
            actual = wintypes.POINT()
            if (not user.GetCursorPos(ctypes.byref(actual)) or
                    (actual.x, actual.y) != (point.x, point.y) or
                    user.GetAncestor(user.WindowFromPoint(actual), 2) != handle or
                    user.GetForegroundWindow() != handle):
                raise ValueError("The selected window changed before the click.")
            if action == "click":
                user.mouse_event(0x0002, 0, 0, 0, 0)
                user.mouse_event(0x0004, 0, 0, 0, 0)
            elif action in {"scroll-up", "scroll-down"}:
                user.mouse_event(0x0800, 0, 0, 120 if action == "scroll-up" else -120, 0)
            return {"title": title, "x": x, "y": y, "action": action}

    def _global_click(self, x: int, y: int, action: str, text: str) -> dict:
        user = self._win32()
        width, height = user.GetSystemMetrics(0), user.GetSystemMetrics(1)
        if action == "wait-color":
            raise ValueError("wait-color requires a bound window.")
        if action in KEY_ACTIONS:
            self._global_keyboard(user, action, text)
            return {"scope": "full-screen", "action": action}
        if not 0 <= x < width or not 0 <= y < height:
            raise ValueError("Coordinates fall outside the visible desktop.")
        if not user.SetCursorPos(x, y):
            raise ValueError("Windows refused the pointer move.")
        if action == "click":
            user.mouse_event(0x0002, 0, 0, 0, 0)
            user.mouse_event(0x0004, 0, 0, 0, 0)
        elif action in {"scroll-up", "scroll-down"}:
            user.mouse_event(0x0800, 0, 0, 120 if action == "scroll-up" else -120, 0)
        return {"scope": "full-screen", "x": x, "y": y, "action": action}

    @staticmethod
    def _global_keyboard(user, action, text):
        if action == "type":
            for character in text:
                code = ord(character)
                user.keybd_event(0, code, 0x0004, 0)
                user.keybd_event(0, code, 0x0006, 0)
            return
        vk = {"tab": 9, "left": 37, "up": 38, "right": 39, "down": 40, "enter": 13,
              "escape": 27, "space": 32, "home": 36, "end": 35, "backspace": 8, "delete": 46}[action]
        user.keybd_event(vk, 0, 0, 0)
        user.keybd_event(vk, 0, 0x0002, 0)

    def screenshot(self) -> dict:
        if not self.available:
            raise ValueError("Windows pointer control is disabled.")
        try:
            from PIL import ImageGrab
        except ImportError:
            raise ValueError("Install the desktop extra with Pillow for computer screenshots.") from None
        from ctypes import wintypes

        with self.lock:
            user = self._win32()
            if self.full_computer:
                width, height = user.GetSystemMetrics(0), user.GetSystemMetrics(1)
                image = ImageGrab.grab(all_screens=True)
                output = BytesIO()
                image.save(output, format="JPEG", quality=82, optimize=True)
                encoded = base64.b64encode(output.getvalue()).decode("ascii")
                return {"scope": "full-screen", "width": width, "height": height,
                        "image": "data:image/jpeg;base64," + encoded}
            handle, _, title, region = self._validate_target(user)
            top_left = wintypes.POINT(0, 0)
            bottom_right = wintypes.POINT(region.right, region.bottom)
            if not user.ClientToScreen(handle, ctypes.byref(top_left)) or not user.ClientToScreen(handle, ctypes.byref(bottom_right)):
                raise ValueError("The selected window could not be captured.")
            image = ImageGrab.grab(bbox=(top_left.x, top_left.y, bottom_right.x, bottom_right.y), all_screens=True)
            output = BytesIO()
            image.save(output, format="JPEG", quality=82, optimize=True)
            encoded = base64.b64encode(output.getvalue()).decode("ascii")
            return {"title": title, "width": region.right, "height": region.bottom,
                    "image": "data:image/jpeg;base64," + encoded}

    def stop_plan(self):
        self.cancel.set()
        return {"stopped": True}

    @staticmethod
    def parse_plan(script):
        if not isinstance(script, str) or len(script) > 2048:
            raise ValueError("Use up to 2048 characters.")
        steps = []
        for line in script.splitlines():
            line = line.strip()
            if not line:
                continue
            match = re.fullmatch(
                r"(click|move|scroll-up|scroll-down|wait-color) +(\d{1,5}) +(\d{1,5})(?: +#([a-fA-F0-9]{6}))?",
                line,
            )
            if match:
                action, x, y, color = match.groups()
                if (action == "wait-color") != bool(color) or max(int(x), int(y)) > 32767:
                    raise ValueError("Use wait-color X Y #RRGGBB or a pointer action X Y.")
                steps.append((action, int(x), int(y), color or ""))
            elif match := re.fullmatch(r"wait-change(?: +(\d{1,5}) +(\d{1,5}) +(\d{1,5}) +(\d{1,5}))?", line):
                if match.group(1) is None:
                    steps.append(("wait-change", 0, 0, ""))
                else:
                    rx, ry, rw, rh = map(int, match.groups())
                    if max(rx, ry, rw, rh) > 32767 or rw < 1 or rh < 1:
                        raise ValueError("Use wait-change or wait-change X Y W H with positive size.")
                    steps.append(("wait-change", rx, ry, f"{rw}x{rh}"))
            elif match := re.fullmatch(r"pause +(\d{2,4})", line):
                ms = int(match.group(1))
                if not 50 <= ms <= 2000:
                    raise ValueError("Pause must be between 50 and 2000 ms.")
                steps.append(("pause", ms, 0, ""))
            elif line == "verify-change":
                steps.append(("verify-change", 0, 0, ""))
            elif line.startswith("type ") and len(line) <= 261 and line.isprintable():
                steps.append(("type", 0, 0, line[5:]))
            elif line in ("left", "right", "up", "down", "tab", "enter", "escape", "space", "home", "end", "backspace", "delete"):
                steps.append((line, 0, 0, ""))
            else:
                raise ValueError(f"Check workflow step {len(steps) + 1}.")
        if not 1 <= len(steps) <= 12:
            raise ValueError("Use 1 to 12 steps.")
        return steps

    @classmethod
    def draft_from_steps(
        cls, items: list[dict], target_width: int | None = None, target_height: int | None = None, *, normalized: bool = True
    ) -> dict:
        """Convert structured vision-grounded steps into a validated, unapproved script."""
        if not isinstance(items, list) or not 1 <= len(items) <= 12:
            raise ValueError("Provide 1 to 12 desktop workflow steps.")
        scaled = bool(normalized and target_width and target_height)
        warnings = []
        if normalized and not (target_width and target_height):
            warnings.append("No window bound yet; coordinates use 0-1000 normalized scale. Bind a window and adjust before running.")
        lines = []
        for idx, item in enumerate(items, 1):
            if not isinstance(item, dict) or not isinstance(item.get("action"), str):
                raise ValueError(f"Step {idx} needs an action.")
            act = item["action"].strip().lower()
            if act in ("click", "move", "scroll-up", "scroll-down", "wait-color"):
                raw_x, raw_y = item.get("x"), item.get("y")
                if type(raw_x) is not int or type(raw_y) is not int:
                    raise ValueError(f"Step {idx} ({act}) needs integer x and y.")
                if normalized:
                    if not 0 <= raw_x <= 1000 or not 0 <= raw_y <= 1000:
                        raise ValueError(f"Step {idx} normalized coordinates must be 0 to 1000.")
                    px = min(target_width - 1, max(0, round(raw_x * target_width / 1000))) if scaled else raw_x
                    py = min(target_height - 1, max(0, round(raw_y * target_height / 1000))) if scaled else raw_y
                else:
                    px, py = raw_x, raw_y
                if act == "wait-color":
                    color = str(item.get("color", "")).lstrip("#")
                    if not re.fullmatch(r"[a-fA-F0-9]{6}", color):
                        raise ValueError(f"Step {idx} wait-color needs a 6-digit hex color.")
                    lines.append(f"wait-color {px} {py} #{color}")
                else:
                    lines.append(f"{act} {px} {py}")
            elif act == "wait-change":
                if all(k in item for k in ("x", "y", "width", "height")):
                    rx, ry, rw, rh = item["x"], item["y"], item["width"], item["height"]
                    if any(type(v) is not int for v in (rx, ry, rw, rh)):
                        raise ValueError(f"Step {idx} wait-change region requires integers.")
                    if scaled:
                        rx = min(target_width - 1, max(0, round(rx * target_width / 1000)))
                        ry = min(target_height - 1, max(0, round(ry * target_height / 1000)))
                        rw = max(1, min(target_width - rx, round(rw * target_width / 1000)))
                        rh = max(1, min(target_height - ry, round(rh * target_height / 1000)))
                    lines.append(f"wait-change {rx} {ry} {rw} {rh}")
                else:
                    lines.append("wait-change")
            elif act == "pause":
                ms = item.get("ms", 400)
                if type(ms) is not int:
                    raise ValueError(f"Step {idx} pause needs integer ms.")
                lines.append(f"pause {ms}")
            elif act == "verify-change":
                lines.append("verify-change")
            elif act == "type":
                text = item.get("text", "")
                lines.append(f"type {text}")
            elif act in ("left", "right", "up", "down", "tab", "enter", "escape", "space", "home", "end", "backspace", "delete"):
                lines.append(act)
            else:
                raise ValueError(f"Unsupported drafted action: {act}.")
        script = "\n".join(lines)
        parsed = cls.parse_plan(script)
        return {"script": script, "steps": len(parsed), "scaled": scaled, "warnings": warnings}

    def _snapshot_digest(self, user, handle, x: int = 0, y: int = 0, w: int = 0, h: int = 0) -> str | None:
        """Hash only the bound window's client pixels in memory. Never stores screenshots."""
        from ctypes import wintypes

        if not user.IsWindow(handle):
            return None
        region = wintypes.RECT()
        if not user.GetClientRect(handle, ctypes.byref(region)) or region.right <= 0 or region.bottom <= 0:
            return None
        cw, ch = region.right, region.bottom
        if w <= 0 or h <= 0:
            x, y, w, h = 0, 0, cw, ch
        elif x + w > cw or y + h > ch:
            raise ValueError("Observation region falls outside the selected window.")
        gdi = ctypes.WinDLL("gdi32")
        user.GetDC.argtypes = [wintypes.HWND]
        user.GetDC.restype = wintypes.HDC
        user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi.CreateCompatibleDC.restype = wintypes.HDC
        gdi.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        gdi.CreateCompatibleBitmap.restype = wintypes.HBITMAP
        gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi.SelectObject.restype = wintypes.HGDIOBJ
        gdi.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                               wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
        gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi.DeleteDC.argtypes = [wintypes.HDC]
        gdi.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                  ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
            ]

        dc = user.GetDC(handle)
        if not dc:
            return None
        mem_dc = bmp = old = None
        try:
            mem_dc = gdi.CreateCompatibleDC(dc)
            bmp = gdi.CreateCompatibleBitmap(dc, w, h)
            if not mem_dc or not bmp:
                return None
            old = gdi.SelectObject(mem_dc, bmp)
            if not gdi.BitBlt(mem_dc, 0, 0, w, h, dc, x, y, 0x00CC0020):
                return None
            hdr = BITMAPINFOHEADER()
            hdr.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            hdr.biWidth = w
            hdr.biHeight = -h
            hdr.biPlanes = 1
            hdr.biBitCount = 32
            hdr.biCompression = 0
            buf = (ctypes.c_ubyte * (w * h * 4))()
            if not gdi.GetDIBits(mem_dc, bmp, 0, h, buf, ctypes.byref(hdr), 0):
                return None
            return sha256(bytes(buf)).hexdigest()
        finally:
            if mem_dc and old:
                gdi.SelectObject(mem_dc, old)
            if bmp:
                gdi.DeleteObject(bmp)
            if mem_dc:
                gdi.DeleteDC(mem_dc)
            user.ReleaseDC(handle, dc)

    def _capture_digest(self, x: int = 0, y: int = 0, w: int = 0, h: int = 0) -> str | None:
        if not self.target:
            return None
        user = self._win32()
        handle = self.target[0]
        if not user.IsWindow(handle):
            return None
        self._validate_target(user)
        return self._snapshot_digest(user, handle, x, y, w, h)

    @staticmethod
    def _format_step(step: tuple[str, int, int, str]) -> str:
        action, x, y, value = step
        if action in COORD_ACTIONS:
            return f"{action} {x} {y}" + (f" #{value}" if value else "")
        if action == "wait-change":
            if value:
                w, h = value.split("x")
                return f"wait-change {x} {y} {w} {h}"
            return "wait-change"
        if action == "pause":
            return f"pause {x}"
        if action == "type":
            return f"type {value}"
        return action

    def run_plan(self, script, binding, approved):
        if not self.available or approved is not True:
            raise ValueError("Review and approve the workflow.")
        steps = self.parse_plan(script)
        if not self.lock.acquire(False):
            raise ValueError("Desktop is busy.")
        trace = []
        try:
            if not self.target or not binding or binding != self.binding:
                raise ValueError("Bind the window again.")
            self.cancel.clear()
            self.running = True
            self.deadline = time.monotonic() + 30
            self._pause(3)
            baseline = self._capture_digest()
            for index, step in enumerate(steps, 1):
                action, x, y, value = step
                step_started = time.monotonic()
                try:
                    if action == "pause":
                        self._pause(x / 1000.0)
                        if self.target:
                            user = self._win32()
                            if user.IsWindow(self.target[0]):
                                self._validate_target(user)
                    elif action == "verify-change":
                        self._pause(0.05)
                        current = self._capture_digest()
                        if baseline is None or current is None:
                            raise ValueError("Window pixel verification is unavailable.")
                        if current == baseline:
                            raise ValueError("Target window did not visually change.")
                    elif action == "wait-change":
                        rw, rh = (map(int, value.split("x")) if value else (0, 0))
                        before = self._capture_digest(x, y, rw, rh)
                        if before is None:
                            raise ValueError("Window pixel observation is unavailable.")
                        limit = time.monotonic() + 4
                        while True:
                            self._pause(0.12)
                            after_wait = self._capture_digest(x, y, rw, rh)
                            if after_wait is not None and after_wait != before:
                                break
                            if time.monotonic() >= limit:
                                raise ValueError("Expected screen change did not appear.")
                    else:
                        limit = time.monotonic() + 4
                        while True:
                            self._pause(0.12)
                            result = self.click(x, y, True, action, value)
                            if action != "wait-color" or result["matched"]:
                                break
                            if time.monotonic() >= limit:
                                raise ValueError("Expected color did not appear.")
                except ValueError as exc:
                    remaining = "\n".join(self._format_step(s) for s in steps[index - 1:])
                    self.last_report = {
                        "status": "stopped",
                        "steps_completed": index - 1,
                        "total_steps": len(steps),
                        "failed_step": index,
                        "failed_action": action,
                        "error": str(exc),
                        "remaining_script": remaining,
                        "title": self.target[2],
                        "trace": trace,
                    }
                    raise ValueError(
                        f"Stopped at step {index} ({action}). {exc} "
                        f"{index - 1} prior step(s) already sent."
                    ) from None
                trace.append({
                    "step": index,
                    "action": action,
                    "elapsed_ms": round((time.monotonic() - step_started) * 1000),
                })
            after = self._capture_digest()
            changed = bool(baseline is not None and after is not None and after != baseline)
            report = {
                "status": "completed",
                "steps": len(steps),
                "steps_completed": len(steps),
                "title": self.target[2],
                "changed": changed,
                "verified": baseline is not None and after is not None,
                "trace": trace,
            }
            self.last_report = report
            return report
        finally:
            self.running = False
            self.lock.release()

    def _pause(self, seconds):
        user = self._win32()
        end = time.monotonic() + seconds
        while True:
            if self.cancel.is_set() or user.GetAsyncKeyState(27) & 0x8000 or time.monotonic() >= self.deadline:
                raise ValueError("Workflow cancelled or timed out.")
            remaining = end - time.monotonic()
            if remaining <= 0:
                return
            self.cancel.wait(min(0.04, remaining))

    def _color(self, user, handle, point, value):
        from ctypes import wintypes as w

        if user.GetAncestor(user.WindowFromPoint(point), 2) != handle:
            raise ValueError("Observation point is obscured.")
        user.GetDC.restype = w.HDC
        user.ReleaseDC.argtypes = [w.HWND, w.HDC]
        gdi = ctypes.WinDLL("gdi32")
        gdi.GetPixel.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int]
        user.ScreenToClient.argtypes = [w.HWND, ctypes.POINTER(w.POINT)]
        if not user.ScreenToClient(handle, ctypes.byref(point)):
            raise ValueError("Invalid observation point.")
        user.GetDC.argtypes = [w.HWND]
        dc = user.GetDC(handle)
        if not dc:
            raise ValueError("Screen unavailable.")
        try:
            color = gdi.GetPixel(dc, point.x, point.y)
            if color < 0:
                raise ValueError("Pixel unavailable.")
            return {"matched": color == int.from_bytes(bytes.fromhex(value), "little")}
        finally:
            user.ReleaseDC(handle, dc)
