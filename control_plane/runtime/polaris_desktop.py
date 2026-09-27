#!/usr/bin/env python3
from __future__ import annotations

import argparse
import subprocess
import sys
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATIC_HTML = BASE_DIR / "polaris_dashboard.static.html"
RENDER_SCRIPT = BASE_DIR / "polaris_dashboard.py"
DEFAULT_TITLE = "Polaris Control Plane"


def ensure_static_html(python_executable: str) -> Path:
    if STATIC_HTML.exists():
        return STATIC_HTML

    if not RENDER_SCRIPT.exists():
        raise FileNotFoundError(
            f"Cannot generate static dashboard because script is missing: {RENDER_SCRIPT}"
        )

    subprocess.run(
        [python_executable, str(RENDER_SCRIPT), "--render-static"],
        cwd=str(BASE_DIR),
        check=True,
    )

    if not STATIC_HTML.exists():
        raise FileNotFoundError(
            f"Static dashboard was not generated: {STATIC_HTML}"
        )

    return STATIC_HTML


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Launch the Polaris dashboard in a native desktop window. "
            "Compatibility baseline when multiple Python interpreters are present: "
            "./.venv/bin/python "
            "control_plane/runtime/polaris_desktop.py"
        )
    )
    parser.add_argument(
        "--title",
        default=DEFAULT_TITLE,
        help="Window title for the desktop app.",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=1440,
        help="Initial window width.",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=960,
        help="Initial window height.",
    )
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python executable used to render the static dashboard when needed.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable pywebview debug mode when available.",
    )
    return parser


def open_in_browser(static_file: Path) -> None:
    print(
        "pywebview is not installed; falling back to opening the static dashboard in the default browser.\n"
        "Install pywebview with: ./.venv/bin/python -m pip install pywebview==6.1"
    )
    webbrowser.open(static_file.resolve().as_uri())


def main() -> None:
    args = build_parser().parse_args()
    static_file = ensure_static_html(args.python)

    try:
        import webview  # type: ignore
    except ImportError:
        open_in_browser(static_file)
        return

    webview.create_window(
        title=args.title,
        url=static_file.resolve().as_uri(),
        width=args.width,
        height=args.height,
    )
    webview.start(debug=args.debug)


if __name__ == "__main__":
    main()
