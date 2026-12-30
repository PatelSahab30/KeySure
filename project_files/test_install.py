"""Check that Python includes its standard Tkinter/Tcl-Tk support."""

import sys
import tkinter
from tkinter import ttk


def main() -> int:
    if sys.version_info < (3, 10):
        print(f"Python 3.10 or newer is required; found {sys.version.split()[0]}.")
        return 1
    try:
        # Importing these modules verifies the Tk widget layer is installed.
        _ = tkinter.TkVersion, ttk.Treeview
    except Exception as exc:
        print(f"Python Tk support is unavailable: {exc}")
        print("Install Python with Tcl/Tk support enabled.")
        return 1
    print(f"Ready: Python Tk {tkinter.TkVersion} is available.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
