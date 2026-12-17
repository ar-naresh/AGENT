"""Opt-in native smoke test. Uses only a disposable Win32 edit control."""
import ctypes as c
from ctypes import wintypes as w
import os
from unittest.mock import patch
from pavilion.screen import Desktop


def main():
    device=Desktop(True)
    u=device._win32()
    u.CreateWindowExW.restype=w.HWND
    u.CreateWindowExW.argtypes=[w.DWORD,w.LPCWSTR,w.LPCWSTR,w.DWORD,c.c_int,c.c_int,c.c_int,c.c_int,w.HWND,w.HMENU,w.HINSTANCE,c.c_void_p]
    for name in ["DestroyWindow","SetFocus","SetForegroundWindow"]:
        getattr(u,name).argtypes=[w.HWND]
    top=u.CreateWindowExW(8,"STATIC","Pavilion temporary control test",0x10CF0000,100,120,450,120,None,None,None,None)
    assert top
    try:
        child=u.CreateWindowExW(0,"EDIT","",0x50800000,10,10,310,35,top,None,None,None)
        assert child
        u.SetForegroundWindow(top)
        u.SetFocus(child)
        msg=w.MSG()
        def drain():
            while u.PeekMessageW(c.byref(msg),None,0,0,1):
                u.TranslateMessage(c.byref(msg))
                u.DispatchMessageW(c.byref(msg))
        drain()
        import time
        end=time.monotonic()+70
        while u.GetForegroundWindow()!=top and time.monotonic()<end:
            drain()
            time.sleep(.05)
        u.SetFocus(child)
        assert u.GetForegroundWindow()==top, "Test window not focused. Aborting."
        for _ in range(20):
            drain()
            time.sleep(.02)
        with patch("pavilion.screen.time.sleep"):
            token=device.bind()['binding']
            assert device.target[0]==top and device.target[1]==os.getpid()
            u.GetDC.restype=w.HDC
            u.ReleaseDC.argtypes=[w.HWND,w.HDC]
            u.GetDC.argtypes=[w.HWND]
            dc=u.GetDC(top)
            g=c.WinDLL("gdi32")
            g.GetPixel.argtypes=[w.HDC,c.c_int,c.c_int]
            color=g.GetPixel(dc,250,25)
            u.ReleaseDC(top,dc)
            assert color>=0
            rgb=color.to_bytes(3,"little").hex()
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(1) as pool:
            start=time.monotonic()
            future=pool.submit(device.run_plan,f"wait-color 250 25 #{rgb}\nclick 20 20\ntype Pavilion 42",token,True)
            while not future.done():
                drain()
                time.sleep(.01)
            print("screen workflow",future.result()["steps"],round(time.monotonic()-start,2))
        with patch("pavilion.screen.time.sleep"):
            drain()

            drain()
            data=c.create_unicode_buffer(40)
            u.GetWindowTextW(child,data,40)
            assert data.value=="Pavilion 42", repr(data.value)
            print("PASS native click and text")
            device.target=(top,os.getpid(),"Stale target")
            try: device.click(0,0,True,"enter")
            except ValueError: print("PASS stale window rejected")
            else: raise AssertionError("wrong target accepted")
    finally:
        u.DestroyWindow(top)
if __name__=="__main__": main()

