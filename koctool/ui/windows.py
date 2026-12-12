"""Center application windows on the usable screen area of their owner monitor."""
import sys


def raise_owned(dialog, owner):
    """Keep an import dialog above its editor without pinning other apps."""
    owner=owner.winfo_toplevel()
    if str(dialog.transient())!=str(owner):dialog.transient(owner)
    dialog.lift()
    dialog.focus_set()


def work_area(window):
    """Use the owner's monitor, including monitors left of the primary screen."""
    if sys.platform == 'win32':
        import ctypes
        from ctypes import wintypes as w
        class MonitorInfo(ctypes.Structure):
            _fields_ = [('size', w.DWORD), ('monitor', w.RECT),
                        ('work', w.RECT), ('flags', w.DWORD)]
        user = ctypes.WinDLL('user32', use_last_error=True)
        user.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
        user.MonitorFromWindow.restype = w.HANDLE
        user.GetMonitorInfoW.argtypes = [w.HANDLE, ctypes.POINTER(MonitorInfo)]
        info = MonitorInfo(); info.size = ctypes.sizeof(info)
        monitor = user.MonitorFromWindow(window.winfo_id(), 2)
        if user.GetMonitorInfoW(monitor, ctypes.byref(info)):
            r = info.work
            return r.left, r.top, r.right, r.bottom
    return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()


def centered_geometry(dialog, width, height):
    parent = dialog.master.winfo_toplevel() if dialog.master is not None else dialog
    left, top, right, bottom = work_area(parent)
    width, height = max(1,min(width,right-left-16)),max(1,min(height,bottom-top-48))
    frame_width = frame_height = 0
    if sys.platform == 'win32':
        import ctypes
        from ctypes import wintypes as w
        user = ctypes.WinDLL('user32', use_last_error=True)
        user.GetAncestor.argtypes = [w.HWND, w.UINT];user.GetAncestor.restype = w.HWND
        user.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
        rect = w.RECT()
        hwnd = user.GetAncestor(dialog.winfo_id(), 2)
        if user.GetWindowRect(hwnd, ctypes.byref(rect)):
            frame_width = max(0, rect.right-rect.left-dialog.winfo_width())
            frame_height = max(0, rect.bottom-rect.top-dialog.winfo_height())
    x = left + max(0, (right-left-width-frame_width)//2)
    y = top + max(0, (bottom-top-height-frame_height)//2)
    # '+-N' is an absolute negative desktop coordinate in Tk; '-N' alone
    # means N pixels from the right/bottom of the primary screen.
    return f'{width}x{height}+{x}+{y}'


def install_window_centering(root):
    """Position standard Tk prompts before their first display, never on Map."""
    if getattr(root, '_koc_centering_installed', False):return
    root._koc_centering_installed = True
    from tkinter import simpledialog
    if not getattr(simpledialog._place_window, '_koc_centering', False):
        original = simpledialog._place_window
        def place_prompt(window, parent=None):
            if not getattr(window._root(), '_koc_centering_installed', False):
                return original(window, parent)
            window.wm_maxsize(window.winfo_vrootwidth(), window.winfo_vrootheight())
            show_centered(window)
        place_prompt._koc_centering = True
        simpledialog._place_window = place_prompt
    from koctool.ui.native_paint import install_popup_repaint
    install_popup_repaint(root)


def center_native_dialog(hwnd, position=None):
    """Center this process's Windows message/file dialogs, excluding menus."""
    if sys.platform != 'win32':return False
    import ctypes
    from ctypes import wintypes as w
    user = ctypes.WinDLL('user32', use_last_error=True)
    user.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    user.GetAncestor.argtypes = [w.HWND, w.UINT];user.GetAncestor.restype = w.HWND
    name = ctypes.create_unicode_buffer(32)
    user.GetClassNameW(hwnd, name, len(name))
    if name.value != '#32770' or user.GetAncestor(hwnd, 2) != hwnd:return False
    user.GetWindow.argtypes = [w.HWND, w.UINT];user.GetWindow.restype = w.HWND
    user.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
    user.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, w.UINT]
    owner = user.GetWindow(hwnd, 4) or hwnd
    class MonitorWindow:
        def winfo_id(self):return owner
        def winfo_screenwidth(self):return user.GetSystemMetrics(0)
        def winfo_screenheight(self):return user.GetSystemMetrics(1)
    left, top, right, bottom = work_area(MonitorWindow())
    rect = w.RECT()
    if not user.GetWindowRect(hwnd, ctypes.byref(rect)):return False
    width,height=rect.right-rect.left,rect.bottom-rect.top
    if position is not None and not position.flags & 1:width,height=position.cx,position.cy
    x = left + max(0, (right-left-width)//2)
    y = top + max(0, (bottom-top-height)//2)
    if position is not None:
        position.x,position.y=x,y
        position.flags &= ~2  # clear NOMOVE before Windows applies first-show geometry
        return True
    return bool(user.SetWindowPos(hwnd, None, x, y, 0, 0, 0x15))  # NOSIZE | NOZORDER | NOACTIVATE


def show_centered(dialog, width=None, height=None, *, maximized=False):
    from koctool.ui.theme import install_theme
    # Some viewer constructors and their callers both use this helper. Showing
    # an already open window must not resize or move it for a second time.
    if getattr(dialog, '_koc_opened_centered', False) and dialog.winfo_viewable():return
    dialog.withdraw()
    install_theme(dialog)
    from tkinter import ttk
    dialog.configure(background=ttk.Style(dialog).lookup('TFrame','background'))
    title=dialog.title()
    if title and not title.startswith('King of Colosseum Tool'):
        title=title.removeprefix('King of Colosseum: ').removeprefix('King of Colosseum - ')
        dialog.title('King of Colosseum Tool: '+title)
    parent=dialog.master.winfo_toplevel() if dialog.master is not None else dialog
    left,top,right,bottom=work_area(parent)
    # A minimum larger than the work area overrides Tk's requested geometry.
    # Clamp both together so the bottom buttons never sit below the taskbar.
    minimum=getattr(dialog,'_koc_requested_minimum',dialog.minsize())
    dialog._koc_requested_minimum=minimum
    dialog.minsize(min(minimum[0],max(1,right-left-16)),min(minimum[1],max(1,bottom-top-48)))
    install_window_centering(dialog._root())
    dialog.update_idletasks()
    # Preserve explicit sizes set by the viewer; natural-size popups use reqsize.
    current = dialog.geometry().split('+')[0].split('-')[0].split('x')
    cw, ch = map(int, current)
    width = width or (cw if cw > 1 else dialog.winfo_reqwidth())
    height = height or (ch if ch > 1 else dialog.winfo_reqheight())
    if not dialog.resizable()[1]:height=max(height,dialog.winfo_reqheight())
    dialog._koc_opened_centered = True
    dialog.geometry(centered_geometry(dialog, width, height))
    # Finish the hidden geometry pass before Windows is allowed to paint it.
    dialog.update_idletasks()
    if maximized and sys.platform == 'win32':dialog.state('zoomed')
    else:dialog.deiconify()
