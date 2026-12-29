import time
import tkinter as tk

import pytest

from designations.demo import DemoContext
from designations.gui.app import MainApp


def test_demo_search_runs_in_background_and_fills_the_table(store):
    try:
        app = MainApp(store, DemoContext())
    except tk.TclError:
        pytest.skip("no display available")
    try:
        app.withdraw()
        app.start_search("ARBITRO")
        deadline = time.monotonic() + 20
        while app.search_running and time.monotonic() < deadline:
            app.update()
        assert not app.search_running
        assert len(app.assignments) == 4
        app.result_filter_var.set("rivalta")
        app._render_results()
        assert len(app.visible_assignments) == 1
        app.open_about()
        app.open_manual()
        app.open_people("UDC")
        app.open_settings()
    finally:
        app.destroy()
