# GitHub Codespaces

## Why use a Codespace?

A Codespace gives every contributor the same Python version, system packages,
and project dependencies. It removes most "works on my machine" problems and
lets you review, edit, compile, and test the project from a browser.

The repository contains a development container definition in
`.devcontainer/devcontainer.json`. It:

- Uses Python 3.12 on Debian Bookworm.
- Installs Tkinter and Xvfb for Python GUI/import checks.
- Installs the dependencies from `requirements.txt`.
- Installs the Python and Pylance VS Code extensions.
- Compiles every Python file after the environment is created.

## Create the Codespace

1. Push this repository to GitHub.
2. Open the repository on GitHub.
3. Select **Code > Codespaces > Create codespace on main**.
4. Wait for the container setup to finish.
5. Run:

   ```bash
   python -m compileall -q .
   python -c "import pymupdf, PIL, tkinter; print('Environment ready')"
   ```

## Run a headless smoke test

The application can be imported under a virtual display without opening a
visible desktop window:

```bash
xvfb-run -a python -c "import main, reader_ui; print('Application imports successfully')"
```

## Run the desktop UI

Codespaces does not expose a local Tkinter window directly. For full visual
testing, run the app on a Windows computer with:

```bash
python -m pip install -r requirements.txt
python main.py
```

You can also use a remote desktop or GUI-forwarding solution, but that is
optional and depends on your Codespaces/host setup.

## Updating dependencies

Add runtime dependencies to `requirements.txt`, then rebuild the Codespace
with **Codespaces: Rebuild Container**. Keep dependency ranges bounded so
future upgrades remain predictable.
