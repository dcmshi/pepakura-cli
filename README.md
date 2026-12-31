# pepakura-cli

An unofficial command-line driver for **Pepakura Designer 6** on Windows. Open a 3D model, unfold it, and export the pattern straight from your terminal — including batch conversion.

Pepakura Designer 6 does not ship a native headless CLI. This tool drives the real desktop application via Win32 messages and standard dialogs: it launches `pepakura6.exe`, dismisses import wizards, waits for Unfold, and fills in Pepakura's own export dialogs.

It uses only Python's standard library (`ctypes`, `argparse`, `winreg`, etc.) — no third-party packages required.

## Features

- Opens 3D models (`.obj`, `.mqo`, `.3ds`, `.pdo`, etc.) and waits until the pattern is unfolded.
- Automatically dismisses Pepakura's pre-import info popups and notices (such as `8 edges were merged.`), the `Change Model Coordinates` flip wizard, and the `Set Scale` dialog.
- Exports **PDF** via Pepakura's built-in `Print to PDF` command — this works without a license key, even on trial installs.
- Also supports `.png`, `.jpg`, `.jpeg`, `.bmp`, `.tiff`, `.dxf`, `.svg`, `.eps`, `.emf` and `.pdo` through Pepakura's normal export/save commands (**these require a licensed Pepakura Designer 6**).
- Handles output directories, default filenames, and `Confirm Save As` overwrite prompts automatically.
- Finds `pepakura6.exe` automatically across common install layouts, or via explicit path / environment variable / saved config.
- Serializes concurrent runs with a named Windows mutex so two CLI jobs don't fight over dialogs.

## Requirements

- Windows (tested on Windows 11 with Pepakura Designer 6)
- Python 3.9+ (`python` on PATH, or `py -3`)
- Pepakura Designer 6 installed (it runs on a hidden desktop during conversion)

## Install

### Option 1: Install with pip / pipx (recommended)

```bat
pipx install git+https://github.com/dcmshi/pepakura-cli.git
```

or from a local clone:

```bat
git clone https://github.com/dcmshi/pepakura-cli.git
cd pepakura-cli
pip install .
```

This registers the `pepakura-cli` command on your Python Scripts PATH.

### Option 2: Run directly without installing

Clone the repo and run `pepakura-cli.cmd` from the folder (or add the repo folder to your user `PATH` to run `pepakura-cli` anywhere):

```bat
git clone https://github.com/dcmshi/pepakura-cli.git
cd pepakura-cli
pepakura-cli.cmd --help
```

## Locating `pepakura6.exe`

`pepakura6.exe` is resolved in this order:

1. `--exe PATH` command-line flag
2. `PEPAKURA6_EXE` environment variable
3. Saved config (`%APPDATA%\pepakura-cli\config.json`) set with `pepakura-cli --set-exe`
4. Auto-discovery:
   - `pepakura6.exe` on `PATH`
   - Windows Uninstall registry keys (`HKLM` / `HKCU`, including WOW6432Node) for Pepakura Designer 6
   - `App Paths\pepakura6.exe` registry entries
   - Standard `Program Files` locations and `<drive>:\pepakura6` on fixed drives

Useful commands:

```bat
rem Check where Pepakura is found automatically:
pepakura-cli --print-exe

rem Save an explicit location for future runs:
pepakura-cli --set-exe "D:\path\to\Pepakura6\pepakura6.exe"
```

## Usage

```bat
rem Single input -> specific output PDF:
pepakura-cli model.obj out.pdf

rem Single input -> default name model.pdf in a folder:
pepakura-cli model.obj --out-dir build\pdf

rem Batch conversion to PDF into a folder:
pepakura-cli a.obj b.obj c.obj -o out_dir

rem Use default format when filename has no extension:
pepakura-cli model.obj out --format pdf

rem Watch it work on your own desktop instead of a hidden one:
pepakura-cli model.obj out.pdf --show

rem Leave Pepakura open after finishing (implies --show):
pepakura-cli model.pdo out.pdf --keep-open

rem Increase timeout for heavy models:
pepakura-cli heavy.obj heavy.pdf --timeout 300
```

Run `pepakura-cli --help` for all flags.

### Exit codes

| Code | Meaning |
| ---- | ------- |
| `0` | All requested exports succeeded |
| `1` | One or more exports failed (e.g. format locked by license, timeout) |
| `2` | Invalid arguments or `pepakura6.exe` could not be found |

### Licensing behavior

This tool does not modify Pepakura or bypass its licensing checks. It simply calls menu commands inside the app:

- **Print to PDF** (`Ctrl+Shift+P`) is built into Pepakura Designer 6 and works without entering a license key. It produces a multi-page PDF of the current 2D layout.
- Pepakura's **File > Export** commands (SVG, DXF, PNG, etc.) and **Save As `.pdo`** check for a license key inside Pepakura. On an unlicensed install Pepakura shows its license dialog; `pepakura-cli` detects that dialog, closes it, and exits with code `1` and a clear message. Once you enter a license code inside Pepakura (`License > Enter License Code...`), those formats work through the same CLI.

## How it works / things to know

- **It runs out of sight.** Pepakura is started on a Windows desktop of its own that is never shown. Its window and dialogs exist there as usual and the CLI drives them by message, so nothing appears on your screen and your focus and clipboard are not touched. Pass `--show` to run it on your own desktop and watch (there it is started without taking the foreground). Nothing is left running on the hidden desktop when a job ends.
- **If Pepakura is already open**, a second copy hands its file to the open one, so the run uses that window as with `--show`.
- **Single shared window.** Pepakura 6 routes file opens to a shared window or reuses running instances. When Pepakura was not running before the CLI started, the CLI closes it after each file so batches stay isolated. If you already had Pepakura open before running, it stays open afterwards. Pass `--keep-open` to always leave it open.
- **Layout settings.** Output reflects Pepakura's current 2D layout and settings (paper size, margins, flaps, etc.). Before saving PDF, the CLI unfolds the model if needed but does not change your paper or flap settings.

## License

MIT — see [LICENSE](LICENSE).

Not affiliated with or endorsed by Tama Software Ltd. Pepakura is a trademark of its respective owner.

## Development

Needs [uv](https://docs.astral.sh/uv/). The tests need Windows but not Pepakura.

```bat
uv sync
uv run ruff check && uv run ruff format --check && uv run ty check && uv run pytest
```
