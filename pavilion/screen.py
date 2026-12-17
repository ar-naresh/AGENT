"""Validate explicit screen attachments and offer a Windows pointer action."""
from __future__ import annotations

import base64
import binascii
import ctypes
import os
import subprocess
from pathlib import Path
import sys
import time
from threading import RLock, Event
import secrets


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
    """One reviewed action at a time. No background or elevated input."""
    def __init__(self, enabled: bool = False) -> None:
        self.available = enabled and sys.platform == "win32"
        self.lock = RLock()
        self.cancel = Event()
        self.running = False
        self.binding = None
        self.target = None

    def launch(self, app, approved):
        allowed = {"Notepad": "notepad.exe", "Calculator": "calc.exe", "Paint": "mspaint.exe"}
        if not self.available or approved is not True or not isinstance(app, str) or app not in allowed:
            raise ValueError("Choose and confirm an available application.")
        subprocess.Popen([str(Path(os.environ["SystemRoot"]) / "System32" / allowed[app])])
        return {"app":app}

    def _win32(self):
        from ctypes import wintypes

        user = ctypes.WinDLL("user32")
        user.GetForegroundWindow.restype = wintypes.HWND
        user.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
        user.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
        user.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
        user.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
        user.WindowFromPoint.argtypes = [wintypes.POINT]
        user.WindowFromPoint.restype = wintypes.HWND
        user.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
        user.GetAncestor.restype = wintypes.HWND
        user.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        return user

    def bind(self) -> dict:
        if not self.available:
            raise ValueError("Windows pointer control is disabled.")
        from ctypes import wintypes

        with self.lock:
            time.sleep(3)
            user = self._win32()
            handle = user.GetForegroundWindow()
            length = user.GetWindowTextLengthW(handle)
            title = ctypes.create_unicode_buffer(length + 1)
            user.GetWindowTextW(handle, title, len(title))
            if not handle or not title.value:
                raise ValueError("Choose a foreground application window.")
            process = wintypes.DWORD()
            user.GetWindowThreadProcessId(handle, ctypes.byref(process))
            self.target = (handle, process.value, title.value)
            self.binding = secrets.token_hex(16)
            return {"title": title.value,"binding":self.binding}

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
            messages = [(0x102, int.from_bytes(raw[i:i+2], "little"), 1) for i in range(0,len(raw),2)]
        else:
            vk = {"tab":9,"left":37,"up":38,"right":39,"down":40,"enter":13,"escape":27}[action]
            messages = [(0x100,vk,1),(0x101,vk,0xC0000001)]
        for kind, value, flags in messages:
            if user.GetForegroundWindow() != handle or not user.PostMessageW(info.focus, kind, value, flags):
                raise ValueError("Input interrupted. Inspect the target before retrying.")

    def click(self, x: int, y: int, approved: bool, action: str = "click", text: str = "") -> dict:
        if not self.available or approved is not True:
            raise ValueError("Confirm the local pointer action.")
        if type(x) is not int or type(y) is not int or not 0 <= x <= 32767 or not 0 <= y <= 32767:
            raise ValueError("Enter valid coordinates relative to the selected window.")
        keys = ("type","tab","left","right","up","down","enter","escape")
        if action != "wait-color" and action not in ("click", "move", "scroll-up", "scroll-down", *keys):
            raise ValueError("Choose a supported pointer action.")
        if action == "type" and (not isinstance(text,str) or not 1 <= len(text) <= 256 or not text.isprintable()):
            raise ValueError("Use 1–256 printable characters without line breaks.")
        from ctypes import wintypes

        with self.lock:
            if not self.target:
                raise ValueError("Choose a foreground window before clicking.")
            if not self.running:
                if action=="wait-color":
                    raise ValueError("Use a workflow.")
                time.sleep(3)
            handle, process_id, title = self.target
            user = self._win32()
            if user.GetForegroundWindow() != handle:
                raise ValueError("The selected window is no longer in the foreground.")
            process = wintypes.DWORD()
            user.GetWindowThreadProcessId(handle, ctypes.byref(process))
            region = wintypes.RECT()
            if process.value != process_id or not user.GetClientRect(handle, ctypes.byref(region)):
                raise ValueError("The selected window changed.")
            current = ctypes.create_unicode_buffer(len(title)+2)
            user.GetWindowTextW(handle, current, len(current))
            if current.value != title:
                raise ValueError("Window title changed. Bind it again.")
            if action in keys:
                self._keyboard(user, handle, action, text)
                return {"title": title, "action": action}
            if not 0 <= x < region.right or not 0 <= y < region.bottom:
                raise ValueError("Coordinates fall outside the selected window.")
            point = wintypes.POINT(x, y)
            if not user.ClientToScreen(handle, ctypes.byref(point)):
                raise ValueError("Invalid target.")
            if action=="wait-color":
                return self._color(user,handle,point,text)
            if not user.SetCursorPos(point.x, point.y):
                raise ValueError("Windows refused the pointer move.")
            # Adapted from Opensky app/input-guard.js. Never click a near miss.
            actual = wintypes.POINT()
            if (not user.GetCursorPos(ctypes.byref(actual)) or
                    (actual.x, actual.y) != (point.x,point.y) or
                    user.GetAncestor(user.WindowFromPoint(actual), 2) != handle or
                    user.GetForegroundWindow() != handle):
                raise ValueError("The selected window changed before the click.")
            if action == "click":
                user.mouse_event(0x0002, 0, 0, 0, 0)
                user.mouse_event(0x0004, 0, 0, 0, 0)
            elif action in {"scroll-up", "scroll-down"}:
                user.mouse_event(0x0800, 0, 0, 120 if action == "scroll-up" else -120, 0)
            return {"title": title, "x": x, "y": y, "action": action}

    def stop_plan(self):
        self.cancel.set()
        return {"stopped": True}

    @staticmethod
    def parse_plan(script):
        import re
        if not isinstance(script, str) or len(script)>2048:
            raise ValueError("Use up to 2048 characters.")
        steps=[]
        for line in script.splitlines():
            line=line.strip()
            if not line:
                continue
            match=re.fullmatch(r"(click|move|scroll-up|scroll-down|wait-color) +(\d{1,5}) +(\d{1,5})(?: +#([a-fA-F0-9]{6}))?",line)
            if match:
                action,x,y,color=match.groups()
                if (action=="wait-color") != bool(color) or max(int(x),int(y))>32767:
                    raise ValueError("Use wait-color X Y #RRGGBB or a pointer action X Y.")
                steps.append((action,int(x),int(y),color or ""))
            elif line.startswith("type ") and len(line)<=261 and line.isprintable():
                steps.append(("type",0,0,line[5:]))
            elif line in ("left","right","up","down","tab","enter"):
                steps.append((line,0,0,""))
            else:
                raise ValueError(f"Check workflow step {len(steps)+1}.")
        if not 1<=len(steps)<=12:
            raise ValueError("Use 1 to 12 steps.")
        return steps

    def run_plan(self, script, binding, approved):
        if not self.available or approved is not True:
            raise ValueError("Review and approve the workflow.")
        steps=self.parse_plan(script)
        if not self.lock.acquire(False):
            raise ValueError("Desktop is busy.")
        try:
            if not self.target or not binding or binding != self.binding:
                raise ValueError("Bind the window again.")
            self.cancel.clear()
            self.running=True
            self.deadline=time.monotonic()+30
            self._pause(3)
            for index,(action,x,y,value) in enumerate(steps,1):
                try:
                    limit=time.monotonic()+4
                    while True:
                        self._pause(.12)
                        result=self.click(x,y,True,action,value)
                        if action!="wait-color" or result["matched"]:
                            break
                        if time.monotonic()>=limit:
                            raise ValueError("Expected color did not appear.")
                except ValueError as exc:
                    raise ValueError(f"Stopped at step {index}. {exc}") from None
            return {"steps":len(steps),"title":self.target[2]}
        finally:
            self.running=False
            self.lock.release()

    def _pause(self, seconds):
        user=self._win32()
        end=time.monotonic()+seconds
        while True:
            if self.cancel.is_set() or user.GetAsyncKeyState(27)&0x8000 or time.monotonic()>=self.deadline:
                raise ValueError("Workflow cancelled or timed out.")
            remaining=end-time.monotonic()
            if remaining<=0:
                return
            self.cancel.wait(min(.04,remaining))

    def _color(self,user,handle,point,value):
        from ctypes import wintypes as w
        if user.GetAncestor(user.WindowFromPoint(point),2)!=handle:
            raise ValueError("Observation point is obscured.")
        user.GetDC.restype=w.HDC
        user.ReleaseDC.argtypes=[w.HWND,w.HDC]
        gdi=ctypes.WinDLL("gdi32")
        gdi.GetPixel.argtypes=[w.HDC,ctypes.c_int,ctypes.c_int]
        user.ScreenToClient.argtypes=[w.HWND,ctypes.POINTER(w.POINT)]
        if not user.ScreenToClient(handle,ctypes.byref(point)):
            raise ValueError("Invalid observation point.")
        user.GetDC.argtypes=[w.HWND]
        dc=user.GetDC(handle)
        if not dc:
            raise ValueError("Screen unavailable.")
        try:
            color=gdi.GetPixel(dc,point.x,point.y)
            if color<0:
                raise ValueError("Pixel unavailable.")
            return {"matched":color==int.from_bytes(bytes.fromhex(value),"little")}
        finally:
            user.ReleaseDC(handle,dc)
