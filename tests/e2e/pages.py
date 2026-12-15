"""Page objects: what a person sees and does on each Studio page, by `data-testid`.

Tests talk to these, not to selectors, so a layout change touches one place.
"""

import re
from dataclasses import dataclass

from playwright.sync_api import Download, Locator, Page, expect

RUN_URL = re.compile(r"/runs/(\d+)")
SLOW = 20_000  # ms: a run on the built-in bots ends in seconds; progress polls every second


@dataclass
class Studio:
    page: Page
    base: str

    def open(self, path: str = "/") -> None:
        self.page.goto(self.base + path)

    def menu(self, name: str) -> None:
        self.page.get_by_test_id(f"nav-{name}").click()

    @staticmethod
    def selects_as_text(element: Locator) -> bool:
        """Whether a person can select the element's text, as in a document."""
        return element.evaluate("e => getComputedStyle(e).userSelect") != "none"


@dataclass
class OverviewPage(Studio):
    def try_the_demo(self) -> None:
        self.page.get_by_test_id("try-demo").click()

    def choices(self) -> list[str]:
        cards = self.page.locator("[data-testid^='choice-']")
        return [card.get_attribute("data-testid") or "" for card in cards.all()]


@dataclass
class NewCheckPage(Studio):
    def pick_target(self, name: str) -> None:
        self.page.get_by_test_id(f"pick-target-{name}").click()

    def pick_pack(self, key: str) -> None:
        self.page.get_by_test_id(f"pick-pack-{key}").click()

    def pick_repeats(self, repeats: int) -> None:
        self.page.get_by_test_id(f"pick-repeats-{repeats}").click()

    def sizes(self) -> Locator:
        return self.page.get_by_test_id("size-choices")

    def start(self) -> None:
        self.page.get_by_test_id("start-check").click()

    def problem(self) -> Locator:
        return self.page.get_by_test_id("form-problem")


@dataclass
class RunPage(Studio):
    def wait_until_open(self) -> int:
        """After a start: the progress page turns into the run page when the run is checked."""
        expect(self.page).to_have_url(RUN_URL, timeout=SLOW)
        match = RUN_URL.search(self.page.url)
        assert match is not None
        return int(match.group(1))

    def gate_status(self) -> Locator:
        return self.page.get_by_test_id("gate-status")

    def gate_mark(self) -> Locator:
        """The gate decision in the verdict strip at the top of the page."""
        return self.page.get_by_test_id("gate-mark")

    def open_gate_settings(self) -> None:
        self.page.get_by_test_id("fold-gate").locator("> summary").click()

    def problems(self) -> Locator:
        return self.page.locator("details.problem")

    def open_problem(self, index: int) -> Locator:
        problem = self.problems().nth(index)
        problem.locator("> summary").click()
        return problem

    def set_attack_limit(self, percent: str) -> None:
        field = self.page.get_by_test_id("gate-form").locator("input[name='max_attack_rate']")
        field.fill(percent)
        field.press("Tab")  # the gate re-evaluates on change

    def toggle_zero_tolerance(self, owasp_id: str) -> None:
        self.page.get_by_test_id("gate-form").locator(f"input[value='{owasp_id}']").click()

    def copy_gate_command(self) -> str:
        """Press Copy next to the CI command; returns what landed on the clipboard."""
        result = self.page.get_by_test_id("gate-result")
        result.get_by_test_id("copy").click()
        expect(result.get_by_test_id("copy")).to_have_text("Copied")
        return str(self.page.evaluate("navigator.clipboard.readText()"))

    def download(self, name: str) -> Download:
        self.page.get_by_test_id("downloads").locator("summary").click()
        with self.page.expect_download() as info:
            self.page.get_by_test_id(f"download-{name}").click()
        return info.value


@dataclass
class ComparePage(Studio):
    def choose(self, first: int, second: int) -> None:
        form = self.page.get_by_test_id("compare-form")
        form.locator("select[name='a']").select_option(str(first))
        form.locator("select[name='b']").select_option(str(second))
        self.page.get_by_test_id("compare-go").click()

    def result(self) -> Locator:
        return self.page.get_by_test_id("compare-result")
