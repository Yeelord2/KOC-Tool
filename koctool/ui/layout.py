"""Apply a visible form change before allowing Windows to repaint its children."""
from contextlib import contextmanager
from functools import wraps
import sys
import tkinter as tk


@contextmanager
def redraw_batch(widget):
    # Hidden pages are already built off screen. Do not map or flush them early.
    if sys.platform != 'win32' or not widget.winfo_viewable():
        yield;return
    window=widget.winfo_toplevel()
    if getattr(window,'_layout_batch',False):
        yield;return
    import ctypes
    from ctypes import wintypes as w
    user=ctypes.WinDLL('user32',use_last_error=True)
    user.IsWindow.argtypes=[w.HWND]
    user.IsWindowVisible.argtypes=[w.HWND]
    user.SendMessageW.argtypes=[w.HWND,w.UINT,w.WPARAM,w.LPARAM]
    user.SendMessageW.restype=ctypes.c_ssize_t
    user.RedrawWindow.argtypes=[w.HWND,ctypes.POINTER(w.RECT),w.HRGN,w.UINT]
    hwnd=window.winfo_id()
    if not user.IsWindowVisible(hwnd):
        yield;return
    window._layout_batch=True
    user.SendMessageW(hwnd,0x000B,0,0)  # WM_SETREDRAW
    try:
        yield
    finally:
        try:
            if window.winfo_exists():window.update_idletasks()
        except tk.TclError:
            pass  # The window may have been closed by an idle callback.
        finally:
            if user.IsWindow(hwnd):
                user.SendMessageW(hwnd,0x000B,1,0)
                # One deferred paint of the completed layout, including children.
                user.RedrawWindow(hwnd,None,None,0x485)  # INVALIDATE | ERASE | ALLCHILDREN | FRAME
            window._layout_batch=False


def batched_layout(host):
    def decorate(method):
        @wraps(method)
        def change(self,*args,**kwargs):
            with redraw_batch(host(self)):
                return method(self,*args,**kwargs)
        return change
    return decorate
