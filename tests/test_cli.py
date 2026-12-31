"""Tests that need no Pepakura: argument handling, where the program is looked for, and the Win32
pieces that can be tried on windows of our own."""

import ctypes
import json
import threading

import pytest

import pepakura_cli as pc


def run_parse(argv):
    return pc.parse_args([str(a) for a in argv])


def test_two_names_are_input_and_output(tmp_path):
    model = tmp_path / "model.obj"
    model.write_text("")
    _, jobs = run_parse([model, tmp_path / "out.pdf"])
    assert jobs == [(model.resolve(), (tmp_path / "out.pdf").resolve())]


def test_several_inputs_go_to_a_folder_under_their_own_names(tmp_path):
    a, b, c = (tmp_path / f"{n}.obj" for n in "abc")
    for f in (a, b, c):
        f.write_text("")
    out = tmp_path / "out"
    out.mkdir()
    _, jobs = run_parse([a, b, c, "-o", out])
    assert [j[1] for j in jobs] == [(out / f"{n}.pdf").resolve() for n in "abc"]


def test_a_name_without_extension_takes_the_format(tmp_path):
    model = tmp_path / "model.obj"
    model.write_text("")
    _, jobs = run_parse([model, "-o", tmp_path / "result", "--format", "svg"])
    assert jobs[0][1] == (tmp_path / "result.svg").resolve()


def test_an_unknown_extension_and_a_missing_input_are_refused(tmp_path):
    model = tmp_path / "model.obj"
    model.write_text("")
    with pytest.raises(SystemExit):
        run_parse([model, "-o", tmp_path / "out.xyz"])
    with pytest.raises(SystemExit):
        run_parse([tmp_path / "missing.obj", "-o", tmp_path / "out.pdf"])


def test_format_is_named_without_its_dot(tmp_path):
    model = tmp_path / "model.obj"
    model.write_text("")
    with pytest.raises(SystemExit):
        run_parse([model, "--format", ".pdf"])
    assert run_parse([model, "--format", "pdf"])[1][0][1] == (tmp_path / "model.pdf").resolve()


def test_every_format_has_a_command():
    assert pc.FORMAT_COMMANDS[".pdf"] == pc.CMD_PRINT_TO_PDF
    assert {".pdo", ".svg", ".png", ".dxf"} <= set(pc.FORMAT_COMMANDS)


def test_the_program_is_looked_for_in_order(tmp_path, monkeypatch):
    given, env, saved = (tmp_path / n / "pepakura6.exe" for n in ("given", "env", "saved"))
    for f in (given, env, saved):
        f.parent.mkdir()
        f.write_text("")
    cfg = tmp_path / "config.json"
    monkeypatch.setenv("PEPAKURA_CLI_CONFIG", str(cfg))
    monkeypatch.setattr(pc, "candidate_exe_dirs", lambda: [])
    monkeypatch.delenv("PEPAKURA6_EXE", raising=False)
    with pytest.raises(FileNotFoundError):
        pc.find_pepakura_exe()
    assert pc.save_config_exe(saved) == cfg.resolve()
    assert json.loads(cfg.read_text("utf-8"))["exe"] == str(saved.resolve())
    assert pc.find_pepakura_exe() == saved.resolve()
    monkeypatch.setenv("PEPAKURA6_EXE", str(env))
    assert pc.find_pepakura_exe() == env.resolve()
    assert pc.find_pepakura_exe(str(given)) == given.resolve()
    with pytest.raises(FileNotFoundError):
        pc.find_pepakura_exe(str(tmp_path / "nowhere.exe"))


def button(hwnd, ident, text):
    return {"hwnd": hwnd, "cls": "Button", "id": ident, "text": text, "en": True, "vis": True, "w": 80}


def notices(monkeypatch, controls, title="Pepakura Designer 6"):
    """Run the start-up dialog handling on one made-up dialog; returns the buttons pressed."""
    pressed = []
    monkeypatch.setattr(pc, "main_dialogs", lambda main: [101])
    monkeypatch.setattr(pc, "window_text", lambda h: title)
    monkeypatch.setattr(pc, "children_info", lambda h: controls)
    monkeypatch.setattr(pc.u, "PostMessageW", lambda hwnd, msg, w, lp: pressed.append((hwnd, msg)))
    return pc.handle_startup_dialogs(1), pressed


def test_a_notice_with_only_ok_is_dismissed(monkeypatch):
    # Windows gives the only button of such a box id 2, which is why "8 edges were merged." used to hang
    text = {"hwnd": 8, "cls": "Static", "id": 65535, "text": "8 edges were merged.", "en": True, "vis": True, "w": 200}
    acted, pressed = notices(monkeypatch, [button(7, 2, "OK"), text])
    assert acted and pressed == [(7, pc.BM_CLICK)]


def test_a_question_is_left_for_the_user(monkeypatch):
    acted, pressed = notices(monkeypatch, [button(7, 6, "&Yes"), button(8, 7, "&No"), button(9, 2, "Cancel")])
    assert not acted and pressed == []


def test_the_scale_dialog_is_accepted(monkeypatch):
    acted, pressed = notices(monkeypatch, [button(7, 1, "OK"), button(8, 2, "Cancel")], title="Set Scale")
    assert acted and pressed == [(7, pc.BM_CLICK)]


def test_the_file_name_box_is_the_one_inside_the_name_combo(monkeypatch):
    parents = {30: 20, 20: 10, 10: 0, 31: 21, 21: 0}  # edit 30 sits in combo 20 inside combo box 10
    ids = {10: pc.FILENAME_COMBO_ID, 20: 0, 21: 0}
    monkeypatch.setattr(pc.u, "GetParent", lambda h: parents.get(h, 0))
    monkeypatch.setattr(pc.u, "GetDlgCtrlID", lambda h: ids.get(h, 0))
    search = {"hwnd": 31, "id": 0, "w": 900}
    name = {"hwnd": 30, "id": 1001, "w": 400}
    assert pc.filename_edit([search, name]) == 30
    assert pc.filename_edit([search]) is None
    assert pc.filename_edit([{"hwnd": 40, "id": pc.FILENAME_EDIT_ID, "w": 10}]) == 40  # the old style of dialog


def test_a_path_is_put_in_a_real_edit_box_without_focus_or_clipboard(monkeypatch):
    create = pc.u.CreateWindowExW
    create.restype = ctypes.c_void_p
    create.argtypes = (
        [ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_ulong]
        + [ctypes.c_int] * 4
        + [ctypes.c_void_p] * 4
    )
    edit = create(0, "EDIT", "old name.pdf", 0x80, 0, 0, 300, 24, None, None, None, None)  # scrolls sideways
    assert edit
    try:
        box = {"hwnd": edit, "cls": "Edit", "id": 1, "text": "", "en": True, "vis": True, "w": 300}
        monkeypatch.setattr(pc, "children_info", lambda dlg: [box])
        monkeypatch.setattr(pc, "set_clipboard", lambda text: pytest.fail("the clipboard was used"))
        monkeypatch.setattr(pc, "focus_window", lambda hwnd: pytest.fail("the foreground was taken"))
        pc.paste_path_into_dialog(0, r"C:\out\model.pdf")
        assert pc.control_text(edit) == r"C:\out\model.pdf"
    finally:
        pc.u.DestroyWindow(ctypes.c_void_p(edit))


def test_a_private_desktop_has_none_of_the_users_windows():
    seen = {}

    def work():  # a thread of its own: a thread moves desktop only before it has any windows
        try:
            pc.enter_private_desktop()
            seen["windows"] = [h for h in pc.enum_top_windows() if pc.u.IsWindowVisible(h)]
        except OSError as e:
            seen["error"] = e

    t = threading.Thread(target=work)
    t.start()
    t.join(20)
    assert "error" not in seen, seen.get("error")
    assert seen["windows"] == []


def test_a_started_process_reports_when_it_ends():
    class Info:
        hProcess = pc.k32.GetCurrentProcess()
        hThread = None
        dwProcessId = 0

    assert pc.Started(Info()).poll() is None  # this process is still running
