#!/usr/bin/env python3
"""Command-line driver for Pepakura Designer 6 on Windows.

Pepakura Designer 6 has no built-in headless CLI. This tool drives the desktop
application through Win32 messages: it opens a 3D model (.obj, .mqo, .pdo, etc.),
dismisses the import wizards, waits for Unfold, and exports the pattern by
automating Pepakura's own export dialogs.
"""

import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
import winreg
from pathlib import Path

__version__ = "0.1.0"

u = ctypes.windll.user32
k32 = ctypes.windll.kernel32

WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
HWND = ctypes.c_void_p
HMENU = ctypes.c_void_p

u.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(ctypes.c_ulong)]
u.GetWindowThreadProcessId.restype = ctypes.c_ulong
u.GetWindowTextW.argtypes = [HWND, ctypes.c_wchar_p, ctypes.c_int]
u.GetWindowTextW.restype = ctypes.c_int
u.GetClassNameW.argtypes = [HWND, ctypes.c_wchar_p, ctypes.c_int]
u.GetClassNameW.restype = ctypes.c_int
u.GetWindow.argtypes = [HWND, ctypes.c_int]
u.GetWindow.restype = HWND
u.GetParent.argtypes = [HWND]
u.GetParent.restype = HWND
u.GetMenu.argtypes = [HWND]
u.GetMenu.restype = HMENU
u.GetDlgItem.argtypes = [HWND, ctypes.c_int]
u.GetDlgItem.restype = HWND
u.GetDlgCtrlID.argtypes = [HWND]
u.GetDlgCtrlID.restype = ctypes.c_int
u.IsWindow.argtypes = [HWND]
u.IsWindow.restype = ctypes.c_bool
u.IsWindowVisible.argtypes = [HWND]
u.IsWindowVisible.restype = ctypes.c_bool
u.IsWindowEnabled.argtypes = [HWND]
u.IsWindowEnabled.restype = ctypes.c_bool
u.SendMessageW.argtypes = [HWND, ctypes.c_uint, WPARAM, LPARAM]
u.SendMessageW.restype = LPARAM
u.PostMessageW.argtypes = [HWND, ctypes.c_uint, WPARAM, LPARAM]
u.PostMessageW.restype = ctypes.c_bool
u.SetForegroundWindow.argtypes = [HWND]
u.GetForegroundWindow.restype = HWND
u.ShowWindow.argtypes = [HWND, ctypes.c_int]
u.BringWindowToTop.argtypes = [HWND]
u.SetFocus.argtypes = [HWND]
u.SetFocus.restype = HWND
u.OpenClipboard.argtypes = [HWND]
u.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
u.EnumWindows.argtypes = [WNDENUMPROC, LPARAM]
u.EnumChildWindows.argtypes = [HWND, WNDENUMPROC, LPARAM]
u.GetWindowRect.argtypes = [HWND, ctypes.c_void_p]

k32.GetCurrentThreadId.restype = ctypes.c_ulong
k32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
k32.GlobalAlloc.restype = ctypes.c_void_p
k32.GlobalLock.argtypes = [ctypes.c_void_p]
k32.GlobalLock.restype = ctypes.c_void_p
k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
k32.CreateMutexW.restype = ctypes.c_void_p
k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
k32.WaitForSingleObject.restype = ctypes.c_ulong
k32.ReleaseMutex.argtypes = [ctypes.c_void_p]
k32.CloseHandle.argtypes = [ctypes.c_void_p]

WM_COMMAND = 0x0111
WM_CLOSE = 0x0010
BM_CLICK = 0x00F5
GW_OWNER = 4
WM_KEYDOWN = 0x0100
EM_SETSEL = 0x00B1
EM_REPLACESEL = 0x00C2
WM_GETTEXT = 0x000D
WM_GETTEXTLENGTH = 0x000E
SW_SHOWNOACTIVATE = 4
FILENAME_COMBO_ID = 1148  # cmb13 in the common dialogs
FILENAME_EDIT_ID = 1152  # edt1

# Menu command IDs from Pepakura Designer 6's File/Others menus.
CMD_SAVE_AS = 0x8035
CMD_EXPORT_SINGLE = 0x8038
CMD_EXPORT_PER_SHEET = 0x807D
CMD_PRINT_TO_PDF = 0x80BB
CMD_UNFOLD = 0x800D

UNFOLD_BUTTON_ID = 1078

FORMAT_COMMANDS = {
    ".pdf": CMD_PRINT_TO_PDF,
    ".png": CMD_EXPORT_SINGLE,
    ".jpg": CMD_EXPORT_SINGLE,
    ".jpeg": CMD_EXPORT_SINGLE,
    ".bmp": CMD_EXPORT_SINGLE,
    ".tiff": CMD_EXPORT_SINGLE,
    ".dxf": CMD_EXPORT_SINGLE,
    ".svg": CMD_EXPORT_PER_SHEET,
    ".eps": CMD_EXPORT_SINGLE,
    ".emf": CMD_EXPORT_SINGLE,
    ".pdo": CMD_SAVE_AS,
}

MODELESS_TITLES = {
    "Edit Flaps",
    "Model Edit",
    "Divide edges and make them smooth",
    "Edge Color",
    "Find Text",
    "Folding/Unfolding Animation",
    "Display Settings",
    "Texture Configuration",
    "Part List",
    "Object List",
}


STARTED = []  # the Pepakura processes this run started
DESKTOP_NAME = "pepakura-cli"
HEADLESS = False  # set by main(): Pepakura runs on a desktop of its own, off the screen


class StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("lpReserved", ctypes.c_wchar_p),
        ("lpDesktop", ctypes.c_wchar_p),
        ("lpTitle", ctypes.c_wchar_p),
        ("dwX", ctypes.c_ulong),
        ("dwY", ctypes.c_ulong),
        ("dwXSize", ctypes.c_ulong),
        ("dwYSize", ctypes.c_ulong),
        ("dwXCountChars", ctypes.c_ulong),
        ("dwYCountChars", ctypes.c_ulong),
        ("dwFillAttribute", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("wShowWindow", ctypes.c_ushort),
        ("cbReserved2", ctypes.c_ushort),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", ctypes.c_void_p),
        ("hStdOutput", ctypes.c_void_p),
        ("hStdError", ctypes.c_void_p),
    ]


class ProcessInfo(ctypes.Structure):
    _fields_ = [
        ("hProcess", ctypes.c_void_p),
        ("hThread", ctypes.c_void_p),
        ("dwProcessId", ctypes.c_ulong),
        ("dwThreadId", ctypes.c_ulong),
    ]


class Started:
    """A process started with CreateProcess: just what open_model and main need of it."""

    def __init__(self, info):
        self.handle, self.pid, self.returncode = info.hProcess, info.dwProcessId, None
        k32.CloseHandle(ctypes.c_void_p(info.hThread))

    def poll(self):
        code = ctypes.c_ulong()
        k32.GetExitCodeProcess(ctypes.c_void_p(self.handle), ctypes.byref(code))
        self.returncode = None if code.value == 259 else code.value  # 259: still running
        return self.returncode

    def kill(self):
        if self.poll() is None:
            k32.TerminateProcess(ctypes.c_void_p(self.handle), 1)


def enter_private_desktop():
    """Make a desktop that is never shown and move this thread onto it.

    Windows, and the messages between them, belong to one desktop. Pepakura is started on this
    one, so its window and every dialog it opens exist as usual but nothing appears on the
    screen and the user's focus is never touched; this thread joins it to find and drive them.
    """
    u.CreateDesktopW.restype = ctypes.c_void_p
    u.CreateDesktopW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_void_p,
    ]
    u.SetThreadDesktop.argtypes = [ctypes.c_void_p]
    desk = u.CreateDesktopW(DESKTOP_NAME, None, None, 0, 0x10000000, None)  # GENERIC_ALL
    if not desk or not u.SetThreadDesktop(desk):
        raise OSError(f"could not make a private desktop (error {k32.GetLastError()})")
    return desk


def start_on_private_desktop(exe, input_path):
    si = StartupInfo()
    si.cb = ctypes.sizeof(si)
    si.lpDesktop = "WinSta0\\" + DESKTOP_NAME
    info = ProcessInfo()
    cmd = ctypes.create_unicode_buffer(subprocess.list2cmdline([str(exe), str(input_path)]))
    k32.CreateProcessW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_ulong,
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    if not k32.CreateProcessW(
        None, cmd, None, None, False, 0, None, str(Path(exe).parent), ctypes.byref(si), ctypes.byref(info)
    ):
        raise OSError(f"could not start {exe} (error {k32.GetLastError()})")
    return Started(info)


def pepakura_running():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq pepakura6.exe", "/NH"], capture_output=True, text=True)
    return "pepakura6.exe" in out.stdout.lower()


class Rect(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def log(verbose, msg):
    if verbose:
        print(f"[pepakura-cli] {msg}", file=sys.stderr, flush=True)


def window_text(hwnd):
    buf = ctypes.create_unicode_buffer(1024)
    u.GetWindowTextW(hwnd, buf, 1024)
    return buf.value


def window_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_pid(hwnd):
    pid = ctypes.c_ulong()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def enum_top_windows():
    result = []

    def cb(h, _):
        result.append(h)
        return True

    u.EnumWindows(WNDENUMPROC(cb), 0)
    return result


def enum_children(hwnd):
    result = []

    def cb(h, _):
        result.append(h)
        return True

    u.EnumChildWindows(hwnd, WNDENUMPROC(cb), 0)
    return result


def find_pepakura_mains():
    mains = []
    for h in enum_top_windows():
        if not u.IsWindowVisible(h):
            continue
        title = window_text(h)
        if "Pepakura Designer" in title and u.GetMenu(h):
            mains.append(h)
    return mains


def owner_chain(h):
    chain = []
    cur = u.GetWindow(h, GW_OWNER)
    while cur:
        chain.append(cur)
        cur = u.GetWindow(cur, GW_OWNER)
    return chain


def main_dialogs(main):
    """Visible modal/dialog popups belonging to this Pepakura main window."""
    out = []
    mpid = window_pid(main)
    main_en = u.IsWindowEnabled(main)
    for h in enum_top_windows():
        if h == main or not u.IsWindowVisible(h):
            continue
        if window_class(h) != "#32770":
            continue
        title = window_text(h)
        if title in MODELESS_TITLES:
            continue
        in_chain = main in owner_chain(h)
        same_proc_modal = window_pid(h) == mpid and not main_en
        if in_chain or same_proc_modal:
            out.append(h)
    return out


def children_info(hwnd):
    info = []
    for ch in enum_children(hwnd):
        r = Rect()
        u.GetWindowRect(ch, ctypes.byref(r))
        info.append(
            {
                "hwnd": ch,
                "cls": window_class(ch),
                "id": u.GetDlgCtrlID(ch),
                "text": window_text(ch),
                "en": bool(u.IsWindowEnabled(ch)),
                "vis": bool(u.IsWindowVisible(ch)),
                "w": r.right - r.left,
            }
        )
    return info


def click_button(dlg, pred):
    for c in children_info(dlg):
        if c["cls"] == "Button" and pred(c):
            u.PostMessageW(c["hwnd"], BM_CLICK, 0, 0)
            return True
    return False


def focus_window(hwnd):
    fg = u.GetForegroundWindow()
    cur = k32.GetCurrentThreadId()
    fg_tid = u.GetWindowThreadProcessId(fg, None) if fg else 0
    app_tid = u.GetWindowThreadProcessId(hwnd, None)
    if fg_tid:
        u.AttachThreadInput(cur, fg_tid, True)
    u.AttachThreadInput(cur, app_tid, True)
    u.ShowWindow(hwnd, 9)  # SW_RESTORE
    u.BringWindowToTop(hwnd)
    u.SetForegroundWindow(hwnd)
    if fg_tid:
        u.AttachThreadInput(cur, fg_tid, False)
    u.AttachThreadInput(cur, app_tid, False)


def key_press(vk, mods=()):
    for m in mods:
        u.keybd_event(m, 0, 0, 0)
    u.keybd_event(vk, 0, 0, 0)
    u.keybd_event(vk, 0, 2, 0)
    for m in reversed(mods):
        u.keybd_event(m, 0, 2, 0)


def set_clipboard(text):
    data = text.encode("utf-16le") + b"\x00\x00"
    u.OpenClipboard(None)
    u.EmptyClipboard()
    h = k32.GlobalAlloc(0x2000, len(data))
    p = k32.GlobalLock(h)
    ctypes.memmove(p, data, len(data))
    k32.GlobalUnlock(h)
    u.SetClipboardData(13, h)  # CF_UNICODETEXT
    u.CloseClipboard()


def control_text(hwnd):
    n = u.SendMessageW(hwnd, WM_GETTEXTLENGTH, 0, 0)
    buf = ctypes.create_unicode_buffer(n + 1)
    u.SendMessageW(hwnd, WM_GETTEXT, n + 1, ctypes.cast(buf, ctypes.c_void_p).value)
    return buf.value


def filename_edit(edits):
    """The file-name box of a standard Save dialog: the edit inside combo box 1148, or edit 1152 in
    the old style of dialog. The dialog has other edit boxes (address bar, search) that are wider."""
    for c in edits:
        if c["id"] == FILENAME_EDIT_ID:
            return c["hwnd"]
        h, depth = u.GetParent(c["hwnd"]), 0
        while h and depth < 3:
            if u.GetDlgCtrlID(h) == FILENAME_COMBO_ID:
                return c["hwnd"]
            h, depth = u.GetParent(h), depth + 1
    return None


def paste_path_into_dialog(dlg, text):
    """Put the output path in the dialog's filename box.

    The text is sent to the box directly, which needs neither the foreground nor the clipboard.
    Only if the box does not take it is the old way used: focus the dialog and paste.
    """
    edits = [c for c in children_info(dlg) if c["cls"] == "Edit" and c["vis"] and c["en"]]
    if not edits:
        raise RuntimeError(f"no filename edit box found in dialog {window_text(dlg)!r}")
    edit = filename_edit(edits) or max(edits, key=lambda e: e["w"])["hwnd"]
    new = ctypes.create_unicode_buffer(text)
    # Replacing the selection, as typing does, makes the box tell the dialog its text changed;
    # WM_SETTEXT changes what is shown but the dialog goes on using the name it had.
    u.SendMessageW(edit, EM_SETSEL, 0, -1)
    u.SendMessageW(edit, EM_REPLACESEL, 0, ctypes.cast(new, ctypes.c_void_p).value)
    if control_text(edit) == text:
        return
    set_clipboard(text)
    focus_window(dlg)
    wp = ctypes.c_ulong()
    u.GetWindowThreadProcessId(dlg, ctypes.byref(wp))
    cur = k32.GetCurrentThreadId()
    u.AttachThreadInput(cur, wp.value, True)
    u.SetFocus(edit)
    time.sleep(0.15)
    key_press(ord("A"), (0x11,))
    time.sleep(0.05)
    key_press(ord("V"), (0x11,))
    time.sleep(0.3)
    u.AttachThreadInput(cur, wp.value, False)


def handle_startup_dialogs(main, verbose=False):
    """Close import wizard dialogs (coordinate flip, scale). Returns True if any closed."""
    acted = False
    for d in main_dialogs(main):
        t = window_text(d)
        if t.startswith("Change Model Coordinates"):
            log(verbose, f"closing coordinate wizard ({t})")
            if not click_button(d, lambda c: c["id"] == 3 or c["text"] == "Close"):
                u.PostMessageW(d, WM_COMMAND, 3, 0)
            acted = True
        elif t == "Set Scale":
            log(verbose, "accepting default Set Scale")
            if not click_button(d, lambda c: c["id"] == 1):
                u.PostMessageW(d, WM_COMMAND, 1, 0)
            acted = True
        elif t.startswith("Pepakura Designer"):
            ctrls = children_info(d)
            ids = {c["id"] for c in ctrls if c["cls"] == "Button"}
            has_ok = any(c["cls"] == "Button" and c["id"] == 1 and c["text"] == "OK" for c in ctrls)
            # A notice with OK as its only button ("8 edges were merged."): Windows gives that
            # button id 2, not 1, when the box has no Cancel.
            buttons = [c for c in ctrls if c["cls"] == "Button" and c["vis"]]
            lone_ok = len(buttons) == 1 and buttons[0]["text"].replace("&", "") == "OK"
            # Dismiss informational/warning boxes only, never Yes/No save prompts.
            if lone_ok:
                log(verbose, f"dismissing notice {read_license_error(d)!r} with OK")
                u.PostMessageW(buttons[0]["hwnd"], BM_CLICK, 0, 0)
                acted = True
            elif has_ok and 6 not in ids and 7 not in ids:
                log(verbose, f"dismissing info dialog {t!r} with OK")
                click_button(d, lambda c: c["id"] == 1)
                acted = True
    return acted


def find_unfold_button_state(main):
    """Return (hwnd, needs_unfold). Button 1078 reads 'Unfold' before unfolding and 'Undo Unfold' after."""
    for c in children_info(main):
        if c["cls"] == "Button" and c["id"] == UNFOLD_BUTTON_ID and "Unfold" in c["text"]:
            needs = "Undo" not in c["text"]
            return c["hwnd"], needs
    return None, False


def open_model(exe, input_path, timeout, verbose=False):
    stem = input_path.stem.lower()
    before = set(find_pepakura_mains())
    log(verbose, f"launching {exe} {input_path}")
    if HEADLESS:
        proc = start_on_private_desktop(exe, input_path)
    else:
        quiet = subprocess.STARTUPINFO()  # show the window without taking the foreground from the user
        quiet.dwFlags = subprocess.STARTF_USESHOWWINDOW
        quiet.wShowWindow = SW_SHOWNOACTIVATE
        proc = subprocess.Popen([str(exe), str(input_path)], startupinfo=quiet)
    STARTED.append(proc)

    deadline = time.time() + 45
    main = None
    while time.time() < deadline:
        mains = find_pepakura_mains()
        for h in mains:
            if stem in window_text(h).lower():
                main = h
                break
        if main:
            break
        # Title is still 'Untitled' until pre-import warning boxes are acknowledged.
        for h in mains:
            if h not in before and "untitled" in window_text(h).lower():
                handle_startup_dialogs(h, verbose)
                if stem in window_text(h).lower():
                    main = h
                    break
        if proc.poll() is not None and not find_pepakura_mains():
            raise RuntimeError(f"Pepakura exited early with code {proc.returncode} opening {input_path}")
        time.sleep(0.5)
    if not main:
        raise RuntimeError(f"timed out waiting for Pepakura window for {input_path.name}")

    log(verbose, f"main window hwnd={main} title={window_text(main)!r}")

    # Settle import wizards.
    idle_checks = 0
    settle_deadline = time.time() + 30
    while time.time() < settle_deadline:
        acted = handle_startup_dialogs(main, verbose)
        dlgs = [window_text(d) for d in main_dialogs(main)]
        wizards = [t for t in dlgs if t.startswith("Change Model Coordinates") or t == "Set Scale"]
        if not acted and not wizards and u.IsWindowEnabled(main):
            idle_checks += 1
            if idle_checks >= 4:
                break
        else:
            idle_checks = 0
        time.sleep(0.5)

    # Ensure the pattern is unfolded. Toolbar button 1078 reads 'Unfold' before and 'Undo Unfold' after.
    unfold_deadline = time.time() + min(timeout, 90)
    last_unfold_sent = 0.0
    while time.time() < unfold_deadline:
        handle_startup_dialogs(main, verbose)
        btn, needs_unfold = find_unfold_button_state(main)
        if not needs_unfold:
            time.sleep(0.5)
            if not main_dialogs(main):
                log(verbose, "pattern is unfolded")
                return main
        elif u.IsWindowEnabled(main):
            if time.time() - last_unfold_sent >= 5.0:
                log(verbose, "sending Unfold command")
                u.PostMessageW(main, WM_COMMAND, CMD_UNFOLD, 0)
                last_unfold_sent = time.time()
        time.sleep(0.4)
    raise RuntimeError(f"timed out waiting for Unfold on {input_path.name}")


def read_license_error(dlg):
    texts = [c["text"] for c in children_info(dlg) if c["cls"] == "Static" and c["text"]]
    return " ".join(texts).strip()


def export_file(main, out_path, fmt, timeout, verbose=False):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    before_mtime = out_path.stat().st_mtime_ns if out_path.exists() else None
    target_str = str(out_path.resolve())

    cmd_id = FORMAT_COMMANDS[fmt]
    log(verbose, f"sending export command {hex(cmd_id)} for {fmt} -> {target_str}")
    u.PostMessageW(main, WM_COMMAND, cmd_id, 0)

    deadline = time.time() + timeout
    submitted_dialog = None
    submit_time = 0.0
    last_size = -1
    stable_since = None

    while time.time() < deadline:
        if not u.IsWindow(main):
            raise RuntimeError("Pepakura main window closed during export")

        dlgs = main_dialogs(main)
        for d in list(dlgs):
            if not u.IsWindow(d):
                continue
            t = window_text(d)
            if t == "License":
                msg = read_license_error(d)
                click_button(d, lambda c: c["id"] == 2 or "Close" in c["text"])
                raise RuntimeError(
                    f"Pepakura refused {fmt} export (license required): {msg or 'license code required'}. "
                    "Enter a license key in Pepakura via License > Enter License Code... "
                    "(PDF export via --format pdf works in the trial version.)"
                )
            if t == "Confirm Save As":
                if click_button(d, lambda c: "Yes" in c["text"]):
                    log(verbose, "confirmed overwrite (Yes)")
                continue
            if t in MODELESS_TITLES:
                continue
            # Save dialog for the export (usually titled "Save As").
            if t in ("Save As", "Export Pattern", "Export") or t.endswith("Save As"):
                if submitted_dialog != d or (u.IsWindowEnabled(d) and time.time() - submit_time > 10):
                    log(verbose, f"entering output path in {t!r} dialog (hwnd={d})")
                    paste_path_into_dialog(d, target_str)
                    time.sleep(0.2)
                    u.PostMessageW(d, WM_COMMAND, 1, 0)
                    submitted_dialog = d
                    submit_time = time.time()
        # Startup wizards shouldn't appear post-open, but keep them cleared.
        handle_startup_dialogs(main, verbose)

        if out_path.exists():
            size = out_path.stat().st_size
            mtime_changed = before_mtime is None or out_path.stat().st_mtime_ns != before_mtime
            export_busy = any(
                window_text(d) in ("Save As", "Confirm Save As", "Printing", "Progress") for d in main_dialogs(main)
            )
            if mtime_changed and size > 0 and not export_busy and u.IsWindowEnabled(main):
                if size != last_size:
                    last_size = size
                    stable_since = time.time()
                elif stable_since is not None and time.time() - stable_since >= 1.5:
                    return out_path

        time.sleep(0.4)

    open_titles = [window_text(d) for d in main_dialogs(main)]
    raise RuntimeError(
        f"timed out exporting {out_path.name} after {timeout}s; "
        f"output_exists={out_path.exists()}, open_dialogs={open_titles}"
    )


def close_pepakura(main, timeout=20, verbose=False):
    log(verbose, "closing Pepakura window")
    u.PostMessageW(main, WM_CLOSE, 0, 0)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not u.IsWindow(main):
            return
        for d in enum_top_windows():
            if not u.IsWindowVisible(d) or window_class(d) != "#32770":
                continue
            if window_pid(d) != window_pid(main):
                continue
            t = window_text(d)
            if "Pepakura" in t:
                click_button(d, lambda c: "No" in c["text"])
        time.sleep(0.5)


def config_path():
    override = os.environ.get("PEPAKURA_CLI_CONFIG")
    if override:
        return Path(override).expanduser().resolve()
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / ".config"
    return base / "pepakura-cli" / "config.json"


def save_config_exe(exe):
    exe = Path(exe).expanduser().resolve()
    if not exe.is_file():
        raise FileNotFoundError(f"pepakura6.exe not found at {exe}")
    cfg = config_path()
    cfg.parent.mkdir(parents=True, exist_ok=True)
    existing = {}
    if cfg.is_file():
        try:
            existing = json.loads(cfg.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    existing["exe"] = str(exe)
    cfg.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
    return cfg


def registry_install_locations():
    """Yield candidate directories from Windows uninstall / App Paths registry entries."""
    uninstall_roots = [
        r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
        r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
    ]
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for sub in uninstall_roots:
            try:
                with winreg.OpenKey(hive, sub) as key:
                    i = 0
                    while True:
                        try:
                            name = winreg.EnumKey(key, i)
                        except OSError:
                            break
                        i += 1
                        try:
                            with winreg.OpenKey(key, name) as sk:
                                vals = {}
                                j = 0
                                while True:
                                    try:
                                        kname, val, _ = winreg.EnumValue(sk, j)
                                    except OSError:
                                        break
                                    j += 1
                                    if kname in ("DisplayName", "InstallLocation", "DisplayIcon"):
                                        vals[kname] = str(val)
                                disp = vals.get("DisplayName", "")
                                if "pepakura" not in disp.lower() or "6" not in disp:
                                    continue
                                if vals.get("InstallLocation"):
                                    yield Path(vals["InstallLocation"])
                                icon = vals.get("DisplayIcon", "").split(",")[0].strip('"')
                                if icon.lower().endswith("pepakura6.exe"):
                                    yield Path(icon).parent
                        except OSError:
                            continue
            except OSError:
                continue

    app_paths = r"Software\Microsoft\Windows\CurrentVersion\App Paths\pepakura6.exe"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for sub in (app_paths, "Software\\WOW6432Node\\" + app_paths):
            try:
                with winreg.OpenKey(hive, sub) as k:
                    val, _ = winreg.QueryValueEx(k, "")
                    if val:
                        yield Path(str(val)).parent
            except OSError:
                continue


def candidate_exe_dirs():
    dirs = []
    which = shutil.which("pepakura6.exe") or shutil.which("pepakura6")
    if which:
        dirs.append(Path(which).parent)

    for p in registry_install_locations():
        dirs.append(p)
        dirs.append(p / "designer")

    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    for base in [pf, pf86, Path(local) if local else None]:
        if base:
            dirs.append(Path(base) / "Pepakura Designer 6")
            dirs.append(Path(base) / "pepakura6")

    # Portable installs are often unpacked to <drive>:\pepakura6.
    drives_mask = k32.GetLogicalDrives()
    for i in range(26):
        if drives_mask & (1 << i):
            root = Path(f"{chr(ord('A') + i)}:\\")
            dirs.append(root / "pepakura6")
            dirs.append(root / "Program Files" / "Pepakura Designer 6")
            dirs.append(root / "Program Files (x86)" / "Pepakura Designer 6")

    seen = set()
    for d in dirs:
        key = str(d).lower()
        if key not in seen:
            seen.add(key)
            yield d


def find_pepakura_exe(explicit=None):
    """Resolve pepakura6.exe from --exe, PEPAURA6_EXE env, config file, or auto-discovery."""
    if explicit:
        p = Path(explicit).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"pepakura6.exe not found at {p}")
        return p

    env_exe = os.environ.get("PEPAKURA6_EXE")
    if env_exe:
        p = Path(env_exe).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"PEPAKURA6_EXE points to missing file: {p}")
        return p

    cfg = config_path()
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            if data.get("exe"):
                p = Path(data["exe"]).expanduser().resolve()
                if p.is_file():
                    return p
        except Exception:
            pass

    for d in candidate_exe_dirs():
        p = d / "pepakura6.exe"
        if p.is_file():
            return p.resolve()

    raise FileNotFoundError(
        "Could not find pepakura6.exe automatically. Run `pepakura-cli --set-exe PATH\\to\\pepakura6.exe`, "
        "pass `--exe PATH`, or set the PEPAURA6_EXE environment variable."
    )


def parse_args(argv):
    p = argparse.ArgumentParser(
        prog="pepakura-cli",
        description=(
            "Automate Pepakura Designer 6 from the command line: open a model, unfold it, "
            "and export it (PDF works without a license; other formats need a licensed Pepakura)."
        ),
        epilog=(
            "Examples:\n"
            "  pepakura-cli model.obj out.pdf\n"
            "  pepakura-cli model.obj --out-dir build\\pdf\n"
            "  pepakura-cli a.obj b.obj -o out_dir\n"
            "  pepakura-cli model.pdo out.pdf --keep-open"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("inputs", nargs="*", help="input 3D model / .pdo files, or INPUT OUTPUT pair")
    p.add_argument("-o", "--output", help="output file (single input) or output directory (multiple inputs)")
    p.add_argument("--out-dir", help="directory to write outputs into (named <stem>.<format>)")
    p.add_argument(
        "--format",
        default="pdf",
        choices=sorted(ext[1:] for ext in FORMAT_COMMANDS),
        help="export format used for output names without an explicit extension (default: pdf)",
    )
    p.add_argument("--keep-open", action="store_true", help="leave Pepakura Designer open afterwards (implies --show)")
    p.add_argument(
        "--show",
        action="store_true",
        help="run Pepakura on your own desktop, where you can watch it (default: on a hidden desktop)",
    )
    p.add_argument("--timeout", type=float, default=120, help="timeout in seconds per model (default: 120)")
    p.add_argument(
        "--exe",
        default=None,
        help="path to pepakura6.exe (otherwise resolved via PEPAURA6_EXE, saved config, or auto-discovery)",
    )
    p.add_argument("--set-exe", metavar="PATH", help="save pepakura6.exe location to config and exit")
    p.add_argument("--print-exe", action="store_true", help="print resolved pepakura6.exe path and exit")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("-v", "--verbose", action="store_true", help="verbose progress to stderr")
    args = p.parse_args(argv)

    if args.set_exe or args.print_exe:
        return args, []
    if not args.inputs:
        p.error("the following arguments are required: inputs")

    raw = list(args.inputs)
    output = args.output
    inputs = raw

    if output is None and len(raw) == 2:
        cand = Path(raw[1])
        if cand.suffix.lower() in FORMAT_COMMANDS or (not cand.exists() and raw[0] and Path(raw[0]).exists()):
            # Treat "INPUT OUTPUT" as pair when second arg isn't an existing input file we meant to batch.
            if cand.suffix.lower() in FORMAT_COMMANDS or not Path(raw[1]).is_file():
                inputs = [raw[0]]
                output = raw[1]

    if args.out_dir and output and len(inputs) == 1:
        p.error("use either -o/--output or --out-dir, not both (or pass -o a directory with multiple inputs)")
    if args.out_dir and output:
        p.error("use either -o/--output or --out-dir, not both")

    jobs = []
    fmt = args.format
    for inp_s in inputs:
        inp = Path(inp_s).expanduser().resolve()
        if not inp.is_file():
            p.error(f"input file not found: {inp}")

        target = None
        out_arg = args.out_dir or output
        if len(inputs) == 1 and out_arg and not Path(out_arg).is_dir():
            outp = Path(out_arg)
            # If -o was given a filename, honor its suffix for format detection.
            ext = outp.suffix.lower()
            if ext in FORMAT_COMMANDS:
                target = outp
            elif ext:
                p.error(f"unsupported output extension {ext!r}; supported: {', '.join(sorted(FORMAT_COMMANDS))}")
            else:
                target = outp.with_suffix("." + fmt)
        else:
            d = Path(out_arg) if out_arg else inp.parent
            target = d / f"{inp.stem}.{fmt}"
        jobs.append((inp, target.resolve()))

    return args, jobs


def main(argv=None):
    args, jobs = parse_args(argv)

    if args.set_exe:
        try:
            cfg = save_config_exe(args.set_exe)
        except FileNotFoundError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(f"Saved pepakura6.exe path to {cfg}: {Path(args.set_exe).resolve()}")
        return 0

    if args.print_exe:
        try:
            print(find_pepakura_exe(args.exe))
        except FileNotFoundError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        return 0

    try:
        exe = find_pepakura_exe(args.exe)
    except FileNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    # Serialize CLI runs via a named Windows mutex (Pepakura 6 shares one GUI instance).
    mutex = k32.CreateMutexW(None, False, "Local\\Pepakura6CLIGuiLock")
    if not mutex:
        print("error: could not create synchronization mutex", file=sys.stderr)
        return 2
    rc = k32.WaitForSingleObject(mutex, int(max(args.timeout * 2, 300) * 1000))
    if rc == 0xFFFFFFFF:
        print("error: failed to acquire Pepakura CLI lock", file=sys.stderr)
        return 2

    global HEADLESS
    HEADLESS = not (args.show or args.keep_open)
    if HEADLESS and pepakura_running():
        # A second Pepakura hands its file to the one already open, which is on the user's desktop.
        print("note: Pepakura Designer is already open, so this run uses its window (as --show).", file=sys.stderr)
        HEADLESS = False
    if HEADLESS:
        try:
            enter_private_desktop()
        except OSError as e:
            print(f"note: {e}; running on your desktop instead.", file=sys.stderr)
            HEADLESS = False
    had_pepakura_before = bool(find_pepakura_mains())
    results = []
    try:
        for idx, (inp, out) in enumerate(jobs):
            main_hwnd = None
            try:
                main_hwnd = open_model(exe, inp, args.timeout, args.verbose)
                fmt = out.suffix.lower()
                export_file(main_hwnd, out, fmt, args.timeout, args.verbose)
                size = out.stat().st_size
                print(f"{out} ({size} bytes)", flush=True)
                results.append((out, True, ""))
            except Exception as e:
                print(f"error: {inp.name}: {e}", file=sys.stderr, flush=True)
                results.append((out, False, str(e)))
            finally:
                if not args.keep_open and not had_pepakura_before and main_hwnd and u.IsWindow(main_hwnd):
                    close_pepakura(main_hwnd, verbose=args.verbose)
                elif not args.keep_open and not had_pepakura_before and (idx + 1) < len(jobs):
                    # If a previous window was already closed or changed handle, clear leftovers before next job.
                    for m in find_pepakura_mains():
                        close_pepakura(m, verbose=args.verbose)
                if HEADLESS:  # nothing may be left running where nobody can see it
                    for proc in STARTED:
                        proc.kill()
                    STARTED.clear()
    finally:
        k32.ReleaseMutex(mutex)
        k32.CloseHandle(mutex)

    return 0 if all(ok for _, ok, _ in results) and results else 1


if __name__ == "__main__":
    sys.exit(main())
