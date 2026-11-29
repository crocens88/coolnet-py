from __future__ import annotations

import contextlib
import gc
from collections.abc import Iterator
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    import tkinter as tk


@pytest.fixture(scope="session")
def _session_tk_root() -> Iterator[tk.Tk]:
    import tkinter as tk

    try:
        root = tk.Tk()
        root.withdraw()
    except tk.TclError as exc:
        pytest.skip(f"Tkinter display unavailable: {exc}")

    try:
        yield root
    finally:
        for child in list(root.winfo_children()):
            with contextlib.suppress(tk.TclError):
                child.destroy()
        with contextlib.suppress(tk.TclError):
            root.update_idletasks()
            root.destroy()
        # FIX: Collect Tcl/Tk objects on main thread to avoid gh-83274 warnings.
        gc.collect()


@pytest.fixture
def tk_root(_session_tk_root: tk.Tk) -> Iterator[tk.Tk]:
    import tkinter as tk

    try:
        yield _session_tk_root
    finally:
        for child in list(_session_tk_root.winfo_children()):
            with contextlib.suppress(tk.TclError):
                child.destroy()
        with contextlib.suppress(tk.TclError):
            _session_tk_root.update_idletasks()
        gc.collect()