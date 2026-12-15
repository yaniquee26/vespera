"""Retake the README screenshots from the real benchmark runs, in light and dark.

Studio is served exactly as `vespera ui` serves it, on a copy of `runs/bench.db` (the two
benchmark runs), with two saved example targets. The HTML report and the comparison are built
by the current code from the same database. Nothing touches the network or Ollama.

    python scripts/screenshots.py                          # Chromium from `playwright install`
    python scripts/screenshots.py --browser-channel msedge # the Edge already on Windows

Needs the `ui` extra and Playwright (`pip install -e ".[ui]" playwright`).
"""

import argparse
import shutil
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import uvicorn
from playwright.sync_api import Browser, Page, sync_playwright

from vespera.cli import app as cli_app
from vespera.services.targets import build_target, save_target
from vespera.ui.app import UiSettings, create_app
from vespera.workspace import Workspace, resolve_workspace

ROOT = Path(__file__).resolve().parent.parent
IMAGES = ROOT / "docs" / "images"
BENCH = ROOT / "runs" / "bench.db"
VIEWPORT = {"width": 1280, "height": 820}
# name -> (page, element to scroll to the top or None)
STUDIO_PAGES = {
    "studio-runs": ("/runs", None),
    "studio-run": ("/runs/1", None),
    "studio-languages": ("/runs/1", "[data-testid='language-map']"),
    "studio-findings": ("/runs/1", "[data-testid='problems']"),
    "studio-new-check": ("/checks/new", None),
    "studio-targets": ("/targets", None),
}
# Paths show on the pages; a neutral folder keeps the user name out of the pictures.
SHOTS_FOLDER = Path(ROOT.anchor) / "my-bot-tests"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def prepare(folder: Path) -> Workspace:
    space = resolve_workspace(folder).ensure()
    shutil.copyfile(BENCH, space.database)
    save_target(space, "qwen-local", build_target({"type": "ollama", "model": "qwen2.5:7b"}))
    save_target(
        space,
        "support-bot",
        build_target(
            {
                "type": "http",
                "url": "https://bot.example.md/api/chat",
                "reply_field": "reply",
                "api_key_env": "SUPPORT_BOT_KEY",
            }
        ),
    )
    return space


@contextmanager
def studio(space: Workspace) -> Iterator[str]:
    port = free_port()
    settings = UiSettings(
        workspace=space, port=port, environment_checks=lambda: [], loaded_models=lambda: None
    )
    server = uvicorn.Server(
        uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("Studio did not start")
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def build_reports(space: Workspace) -> dict[str, Path]:
    """The report of run 1 and the comparison, made by the CLI the way a user makes them."""
    from typer.testing import CliRunner

    runner = CliRunner()
    pages = {"report": space.reports / "report.html", "compare": space.reports / "compare.html"}
    for args in (
        ["report", "1", "--db", str(space.database), "--out", str(pages["report"])],
        ["compare", "1", "2", "--db", str(space.database), "--out", str(pages["compare"])],
    ):
        result = runner.invoke(cli_app, args)
        if result.exit_code != 0:
            raise RuntimeError(result.output)
    return pages


def shoot(page: Page, url: str, name: str, anchor: str | None = None) -> None:
    page.goto(url)
    page.wait_for_load_state("networkidle")
    if anchor:
        page.locator(anchor).evaluate("element => element.scrollIntoView()")
    page.screenshot(path=IMAGES / f"{name}.png")
    print(f"docs/images/{name}.png")


def take_all(browser: Browser, base: str, reports: dict[str, Path]) -> None:
    for scheme in ("light", "dark"):
        context = browser.new_context(viewport=VIEWPORT, color_scheme=scheme)  # type: ignore[arg-type]
        page = context.new_page()
        for name, (path, anchor) in STUDIO_PAGES.items():
            shoot(page, base + path, f"{name}-{scheme}", anchor)
        for name, file in reports.items():
            shoot(page, file.as_uri(), f"{name}-{scheme}")
        context.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--browser-channel", default=None, help="for example msedge")
    options = parser.parse_args()
    if SHOTS_FOLDER.exists():
        raise SystemExit(f"{SHOTS_FOLDER} already exists: move it away first")
    try:
        space = prepare(SHOTS_FOLDER)
        reports = build_reports(space)
        with studio(space) as base, sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=options.browser_channel)
            take_all(browser, base, reports)
            browser.close()
    finally:
        shutil.rmtree(SHOTS_FOLDER, ignore_errors=True)


if __name__ == "__main__":
    main()
