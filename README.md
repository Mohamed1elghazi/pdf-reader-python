# PDF Reader

[![CI](https://github.com/Mohamed1elghazi/pdf-reader-python/actions/workflows/ci.yml/badge.svg)](https://github.com/Mohamed1elghazi/pdf-reader-python/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/Mohamed1elghazi/pdf-reader-python)](https://github.com/Mohamed1elghazi/pdf-reader-python/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

A lightweight desktop PDF reader built with Python, Tkinter, PyMuPDF, and Pillow. The current interface is in German and is designed primarily for Windows.

## Features

- Open multiple PDF files in tabs, including password-protected documents.
- Navigate pages with keyboard, mouse wheel, scrollbars, or the page-number field.
- Zoom in and out, fit a page to the window width, and switch between light and dark themes.
- Search document text and move between matching results.
- Follow internal PDF links and return to the previous position.
- Ask before opening external links, or configure them to open directly.
- Cache rendered pages and pre-render nearby pages for smoother navigation.
- Open the next or previous PDF in the current folder using the keyboard.

This is a reader, not a PDF editor; editing page content, OCR, and annotation tools are not currently provided.

## Requirements

- Python 3.10 or newer
- Windows for the full desktop experience

The application depends on PyMuPDF and Pillow. Tkinter is included with standard Windows Python installations.

## Run from source

From PowerShell in the project directory:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

If PowerShell prevents environment activation, run the environment's Python directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+O` | Open PDF files |
| `Ctrl+W` | Close the active PDF tab |
| `Ctrl+Tab` / `Ctrl+Shift+Tab` | Move between open tabs |
| `Ctrl+Alt+Left` / `Ctrl+Alt+Right` | Move to the previous/next open PDF tab |
| `Ctrl+Alt+PageUp` / `Ctrl+Alt+PageDown` | Open or select the previous/next PDF in the same folder |
| `Ctrl+Left` / `Ctrl+Right` | Previous/next page (when a text field is not focused) |
| `PageUp` / `PageDown` | Previous/next page |
| `Ctrl+F` | Focus document search |
| `F3` / `Shift+F3` | Next/previous search result |
| `Ctrl+G` | Focus the page-number field |
| `Alt+Left` | Return to the previous position after following an internal link |
| `Ctrl++` / `Ctrl+-` | Zoom in/out |
| `Ctrl+0` / `Ctrl+1` | Fit width / 100% zoom |
| `D` or `I` | Toggle dark mode |
| `F11` / `Esc` | Toggle full screen / exit full screen |

Folder navigation sorts PDF filenames alphabetically without regard to case, wraps at the ends, and activates a matching tab instead of opening a duplicate.

## Build a Windows executable

The repository includes a PyInstaller spec file. To build locally:

```powershell
python -m pip install pyinstaller
pyinstaller --noconfirm "PDF Reader.spec"
```

The executable is generated under `dist/` and is intentionally excluded from Git. If binary downloads are needed, publish the executable as an asset attached to a GitHub Release.

## Development and checks

Install the runtime dependencies, then run:

```powershell
python -m compileall -q .
python -m unittest discover -s tests -v
```

GitHub Actions runs these checks on Windows with Python 3.12 for pushes and pull requests to `main`.

Codespaces is configured for editing, importing, and headless checks. A browser Codespace does not display a native Tkinter desktop window; use Windows for full UI testing. See [docs/CODESPACES.md](docs/CODESPACES.md).

## Privacy and external links

PDFs are opened from local paths and are not uploaded by this application. External PDF links can open other applications or websites; by default the reader asks before opening them. Only open documents you trust.

## License

Distributed under the MIT License. See [LICENSE](LICENSE).
