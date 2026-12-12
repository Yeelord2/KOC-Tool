"""Repaint this process's native popups after Windows has finished showing them.

Tk's native menus and message boxes run a Windows modal loop, which can defer
Tcl idle callbacks. A native one-shot timer also runs inside that loop. This
workaround leaves the menu implementation and system-wide settings unchanged.
"""
import ctypes
import os
import sys
from ctypes import wintypes as w


class PopupRepaint:
    def __init__(self):
        self.user = u = ctypes.WinDLL('user32', use_last_error=True)
        event_type = ctypes.WINFUNCTYPE(None, w.HANDLE, w.DWORD, w.HWND, w.LONG, w.LONG, w.DWORD, w.DWORD)
        timer_type = ctypes.WINFUNCTYPE(None, w.HWND, w.UINT, ctypes.c_size_t, w.DWORD)
        self.event_callback = event_type(self._shown)
        self.timer_callback = timer_type(self._timer)
        u.SetWinEventHook.argtypes = [w.DWORD, w.DWORD, w.HMODULE, event_type, w.DWORD, w.DWORD, w.DWORD]
        u.SetWinEventHook.restype = w.HANDLE
        u.UnhookWinEvent.argtypes = [w.HANDLE]
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        u.GetWindowThreadProcessId.restype = w.DWORD
        u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
        u.IsWindowVisible.argtypes = [w.HWND]
        u.RedrawWindow.argtypes = [w.HWND, ctypes.POINTER(w.RECT), w.HRGN, w.UINT]
        u.SetTimer.argtypes = [w.HWND, ctypes.c_size_t, w.UINT, timer_type]
        u.SetTimer.restype = ctypes.c_size_t
        u.KillTimer.argtypes = [w.HWND, ctypes.c_size_t]
        self.pending, self.closed, self.repaint_count = {}, False, 0
        self.centered_dialogs = set()
        self.positioning_dialogs = set()
        subclass_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM, ctypes.c_size_t, ctypes.c_size_t)
        self.position_callback = subclass_type(self._positioning)
        self.controls = c = ctypes.WinDLL('comctl32', use_last_error=True)
        c.SetWindowSubclass.argtypes = [w.HWND, subclass_type, ctypes.c_size_t, ctypes.c_size_t]
        c.RemoveWindowSubclass.argtypes = [w.HWND, subclass_type, ctypes.c_size_t]
        c.DefSubclassProc.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        c.DefSubclassProc.restype = ctypes.c_ssize_t
        hook_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, w.WPARAM, w.LPARAM)
        self.activation_callback = hook_type(self._activating)
        u.SetWindowsHookExW.argtypes = [ctypes.c_int, hook_type, w.HINSTANCE, w.DWORD]
        u.SetWindowsHookExW.restype = w.HHOOK
        u.CallNextHookEx.argtypes = [w.HHOOK, ctypes.c_int, w.WPARAM, w.LPARAM]
        u.CallNextHookEx.restype = ctypes.c_ssize_t
        u.UnhookWindowsHookEx.argtypes = [w.HHOOK]
        thread = ctypes.WinDLL('kernel32').GetCurrentThreadId()
        self.activation_hook = u.SetWindowsHookExW(5, self.activation_callback, None, thread)  # WH_CBT
        self.hooks = [u.SetWinEventHook(event, event, None, self.event_callback, os.getpid(), 0, 0)
                      for event in (6, 0x8002, 0x8001)]  # MENUPOPUPSTART, OBJECT_SHOW, OBJECT_DESTROY

    def _activating(self, code, hwnd, detail):
        # HCBT_ACTIVATE runs inside native modal loops before the first paint.
        # Never reposition a dialog from the delayed repaint timer.
        if code == 5 and not self.closed and hwnd not in self.centered_dialogs:
            from koctool.ui.windows import center_native_dialog
            if center_native_dialog(hwnd):
                self.centered_dialogs.add(hwnd)
                if self.controls.SetWindowSubclass(hwnd,self.position_callback,1,0):self.positioning_dialogs.add(hwnd)
        return self.user.CallNextHookEx(None, code, hwnd, detail)

    def _positioning(self, hwnd, message, wp, lp, identity, data):
        # File dialogs can choose their saved size after activation. Centre the
        # final WINDOWPOS before Windows makes it visible, then stop intervening.
        if hwnd in self.positioning_dialogs and message == 0x46:  # WINDOWPOSCHANGING
            class Position(ctypes.Structure):
                _fields_=[('hwnd',w.HWND),('after',w.HWND),('x',ctypes.c_int),('y',ctypes.c_int),
                          ('cx',ctypes.c_int),('cy',ctypes.c_int),('flags',w.UINT)]
            from koctool.ui.windows import center_native_dialog
            center_native_dialog(hwnd,ctypes.cast(lp,ctypes.POINTER(Position)).contents)
        if message == 0x82 or message == 0x47 and self.user.IsWindowVisible(hwnd):  # NCDESTROY / WINDOWPOSCHANGED
            self.positioning_dialogs.discard(hwnd)
            self.controls.RemoveWindowSubclass(hwnd,self.position_callback,identity)
        return self.controls.DefSubclassProc(hwnd,message,wp,lp)

    def _is_popup(self, hwnd):
        if not hwnd or not self.user.IsWindowVisible(hwnd):
            return False
        pid = w.DWORD()
        self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = ctypes.create_unicode_buffer(32)
        self.user.GetClassNameW(hwnd, name, len(name))
        return pid.value == os.getpid() and name.value in ('#32768', '#32770')

    def _shown(self, _hook, _event, hwnd, _object, _child, _thread, _time):
        if _event == 0x8001:
            if _object == 0 and _child == 0:self.centered_dialogs.discard(hwnd)
            return
        if self.closed or hwnd in self.pending.values() or not self._is_popup(hwnd):
            return
        timer = self.user.SetTimer(None, 0, 60, self.timer_callback)
        if timer:
            self.pending[timer] = hwnd

    def _timer(self, _window, _message, timer, _time):
        self.user.KillTimer(None, timer)
        hwnd = self.pending.pop(timer, None)
        if not self.closed and self._is_popup(hwnd):
            # INVALIDATE | ERASE | ALLCHILDREN | UPDATENOW. Includes native
            # dialog labels/buttons, but never touches a model/texture viewport.
            self.user.RedrawWindow(hwnd, None, None, 0x185)
            self.repaint_count += 1

    def close(self):
        self.closed = True
        for hwnd in self.positioning_dialogs:self.controls.RemoveWindowSubclass(hwnd,self.position_callback,1)
        self.positioning_dialogs.clear()
        if self.activation_hook:
            self.user.UnhookWindowsHookEx(self.activation_hook);self.activation_hook=None
        for hook in self.hooks:
            if hook:
                self.user.UnhookWinEvent(hook)
        self.hooks.clear()
        for timer in self.pending:
            self.user.KillTimer(None, timer)
        self.pending.clear()
        self.centered_dialogs.clear()


def install_popup_repaint(root):
    if sys.platform != 'win32' or hasattr(root, '_popup_repaint'):
        return
    guard = root._popup_repaint = PopupRepaint()
    root.bind('<Destroy>', lambda event: guard.close() if event.widget is root else None, add='+')
