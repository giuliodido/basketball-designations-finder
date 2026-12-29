import pytest

pytest.importorskip("selenium")

from designations.scraper.browser import FIPBrowserNavigator, pick_navigation_select  # noqa: E402
from designations.scraper.http import RateLimiter  # noqa: E402

PAGE = """<form><input name="cognome_arbitro"><select name="codice_campionato"><option value="X">x</option></select></form>
<select name="codice_campionato"><option value="X" selected>Serie C</option></select>"""


class FakeDriver:
    def __init__(self, applied):
        self.page_source = PAGE if applied else PAGE.replace(" selected", "")
        self.closed = False

    def execute_script(self, script, *args):
        return True if "dispatchEvent" in script else []

    def quit(self):
        self.closed = True


def navigator(applied):
    nav = FIPBrowserNavigator(limiter=RateLimiter(0))
    nav.timeout = 0.3
    nav.driver = FakeDriver(applied)
    return nav


def test_search_form_selects_are_ignored():
    assert pick_navigation_select(PAGE, "codice_campionato", "X") == 1
    assert pick_navigation_select(PAGE, "codice_campionato", "Y") == -1


@pytest.mark.parametrize("applied", [True, False])
def test_select_waits_for_the_page_to_confirm(applied):
    assert navigator(applied)._select("codice_campionato", "X") is applied


def test_context_manager_quits_the_driver():
    with navigator(True) as nav:
        driver = nav.driver
    assert driver.closed and nav.driver is None
