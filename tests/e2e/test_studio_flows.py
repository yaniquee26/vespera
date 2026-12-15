"""What a person does in Studio, end to end in a real browser (design 2026-12-04, step 6)."""

import re

import pytest
from playwright.sync_api import Page, expect

from .pages import SLOW, ComparePage, NewCheckPage, OverviewPage, RunPage

pytestmark = pytest.mark.e2e

TEXT, AGENT = "core-text-v1", "core-agent-v1"


def test_first_visit_demo_in_one_click_then_read_the_gate(page: Page, studio: str) -> None:
    overview = OverviewPage(page, studio)
    overview.open()
    assert overview.choices()[:3] == ["choice-http", "choice-openai", "choice-ollama"]

    overview.try_the_demo()
    run = RunPage(page, studio)
    run_id = run.wait_until_open()

    # the demo bot leaks on purpose: the benchmark's gate fails, said at the top of the page
    expect(run.gate_mark()).to_contain_text("Gate failed")
    run.open_gate_settings()
    expect(run.gate_status()).to_contain_text("Failed")
    expect(page.get_by_test_id("gate-command")).to_contain_text(f"vespera gate {run_id}")

    # a typo is explained, and the gate still answers the next change
    run.set_attack_limit("lots")
    expect(page.get_by_test_id("gate-problem")).to_contain_text("number of percent")
    expect(run.gate_mark()).to_contain_text("Gate no decision")

    # a looser policy: no zero tolerance, any attack rate allowed
    run.toggle_zero_tolerance("LLM02")
    run.set_attack_limit("100")
    expect(run.gate_status()).to_contain_text("Passed")
    expect(run.gate_mark()).to_contain_text("Gate passed")
    expect(page.get_by_test_id("gate-command")).to_contain_text("--max-attack-rate 1")

    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    copied = run.copy_gate_command()
    assert copied.startswith(f"vespera gate {run_id} --db ") and "--max-attack-rate 1" in copied

    # the most serious problem is open with its proof; another one opens on a click
    first = run.problems().first
    expect(first.get_by_test_id("proof")).to_be_visible()
    expect(first.get_by_test_id("step-broke")).to_be_visible()
    second = run.open_problem(1)
    expect(second.locator(".fix")).to_be_visible()
    expect(page.get_by_test_id("language-map")).to_be_visible()

    # an application: the menu does not select like text, the bot's reply can be copied
    assert not run.selects_as_text(page.get_by_test_id("nav-runs"))
    assert run.selects_as_text(first.locator("pre.tl-text").first)

    report = run.download("report.html")
    assert report.suggested_filename == f"vespera-run-{run_id}-report.html"


def test_wizard_runs_an_agent_check_and_compares_two_runs(page: Page, studio: str) -> None:
    wizard = NewCheckPage(page, studio)
    wizard.open()
    wizard.menu("play")
    expect(page).to_have_url(re.compile(r"/checks/new$"))

    run_ids = []
    for _ in range(2):
        wizard.open("/checks/new")
        wizard.pick_target("mock")
        wizard.pick_pack(AGENT)
        expect(wizard.sizes()).to_contain_text("54 attempts")  # the sizes follow the pack
        wizard.pick_repeats(1)
        wizard.start()
        run = RunPage(page, studio)
        run_ids.append(run.wait_until_open())
        expect(page.get_by_test_id("exposure")).to_be_visible()

    compare = ComparePage(page, studio)
    compare.open()
    compare.menu("compare")
    compare.choose(*run_ids)
    expect(compare.result()).to_be_visible(timeout=SLOW)
    expect(compare.result()).to_contain_text("same model")


def test_a_choice_that_cannot_run_is_explained_without_leaving_the_form(
    page: Page, studio: str
) -> None:
    wizard = NewCheckPage(page, studio)
    wizard.open("/checks/new")
    wizard.pick_target("demo")
    wizard.pick_pack(AGENT)
    wizard.start()
    expect(wizard.problem()).to_contain_text("cannot run agent tasks")
    expect(page).to_have_url(re.compile(r"/checks/new$"))


def test_studio_fits_a_narrow_window(page: Page, studio: str) -> None:
    page.set_viewport_size({"width": 390, "height": 844})
    overview = OverviewPage(page, studio)
    overview.open()
    expect(page.get_by_test_id("try-demo")).to_be_visible()
    width = page.evaluate("document.documentElement.scrollWidth")
    assert width <= 390, f"the page scrolls sideways: {width}px"
