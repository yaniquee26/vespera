# Vespera Studio as an everyday app — design

Date: 2026-12-04. Status: draft, waiting for the owner's approval.

## Intent

Vespera works today, but only from the command line; Studio can show results and save targets,
not start a test. The owner wants Vespera to look and behave like a normal program that a tester
or a non-developer can install and use with buttons, for any bot or model, not only local Ollama
models. Ollama stays as one option: it is the free local model the project's own benchmark uses.

The product question stays the same: before a company ships a chatbot or an agent, Vespera shows
whether it gives in to attacks in English, Romanian and Russian, leaks customer data (IDNP, +373,
IBAN MD) or takes actions it must not take, with evidence and a 95% interval for every number.

## The rule that comes first: the interface never harms the engine

1. **Studio is a thin layer.** Every button calls the same `services/` function the CLI calls.
   No rule, statistic, scenario or gate logic is written in `ui/`. An architecture test
   (`tests/test_architecture.py`) enforces this: no module under `vespera.ui` imports
   `vespera.runner`, `vespera.agent_runner`, `vespera.stats`, `vespera.findings`,
   `vespera.snapshot` or `vespera.cli`. Running goes through `services`; verdicts are shown
   through the report, compare and gate builders the CLI uses too.
2. **Engine work goes first and the UI follows it.** A new rule, scenario field or measure (for
   example the R2 work) lands in the engine and `services/` with its own tests; Studio shows it
   through the same service or catalog, so engine work never waits for UI work.
3. **The CLI does not change.** Its output stays byte for byte the same (checked as in CLAUDE.md
   §6). All existing tests stay green; CI coverage stays at 98% or more.
4. **One workspace for both.** A run started from the CLI appears in Studio and a run started in
   Studio can be checked, reported and gated from the CLI.
5. **Keys never stored.** Studio keeps only the name of the environment variable, as today.

## Goals

- A first screen that is target-neutral: three equal choices (your bot by URL, a model through an
  OpenAI-style API, a local model through Ollama) and a demo button; the latest result, if any.
- The whole cycle with buttons: add a target, test the connection, choose a pack and languages,
  choose the size (with a hint of how wide the interval will be), start, watch progress, cancel,
  see the result, set and read the gate, compare two runs, download the masked report.
- A Windows app: an installer or a single folder with `Vespera.exe`; a Start-menu shortcut opens
  Studio in its own window; no Python or terminal needed.
- An end-to-end Playwright test of that path in CI.

## Non-goals

- Accounts, cloud hosting, several users, remote access (Studio stays on 127.0.0.1).
- Editing scenarios in the UI (scenario files stay the source).
- macOS and Linux packages, code signing (the unsigned app shows a one-time Windows warning).
- New attack packs or checks as part of this work.

## Anti-goals (a failure even if it works)

- Logic copied into the UI, so the CLI and Studio can disagree on a verdict.
- A key written to a file, the database, a page or a log.
- A change in CLI behaviour or output.
- R2 or other engine work blocked because the UI is half done.

## Look

The owner's direction: professional and minimal, close to an Apple app; translucent surfaces;
achromatic black, grey and white with one accent colour, blue (as orange is the accent of
Claude). The starting point is the existing design concept in `docs/images/studio-*.png` and the
logo `docs/images/logo.svg` / `logo.png` (the light-blue planet with rings), not the current Studio
look (navy surfaces and a "V" mark), which is replaced.

- **Palette.** Near-black background (about `#0b0c0e`), surfaces as layers of grey with
  transparency, hairline borders (white at about 8% opacity), white and grey text. One accent: the
  logo blue (about `#7dc3ff`) for the primary button, the active menu item, links, focus rings and
  interval marks. Red, green and amber only for verdicts, muted, never as decoration. A light theme
  follows the system setting with the same rules (white and light grey, a deeper blue for
  contrast).
- **Translucency.** The side menu and cards are semi-transparent with a background blur
  (`backdrop-filter`), over a soft blue glow in the background, as in the concept. Everything stays
  readable if the blur is not supported.
- **Type and shape.** The system font (San Francisco on Apple, Segoe UI Variable on Windows); no
  font is downloaded. Large light headings, generous spacing, rounded corners (about 12–16 px),
  thin line icons in one style.
- **Logo and app icon.** The planet logo replaces the "V" in Studio and the favicon; the Windows
  app icon (`.ico`) is made from `logo.png`.
- **One brand.** Studio and the HTML report share the same colour tokens today, and a test keeps
  them identical; the report moves to the new palette together with Studio.
- **Accessibility.** Text contrast at least WCAG AA in both themes; the accent never carries
  meaning alone (verdicts also have words).

## Approaches considered

- **A. Windows app (chosen).** Installer, own window (pywebview on the Edge WebView2 engine that
  ships with Windows 11), everything with buttons. Costs two dependencies to approve (PyInstaller,
  pywebview), a ~100 MB download (estimate) and a one-time unsigned-app warning.
- **B. Studio in the browser only.** Same buttons, a shortcut opens a browser tab. Cheaper, but
  installing still needs Python and a terminal.
- **C. Docker image.** Familiar to engineers, not to ordinary users; GPU access for Ollama inside
  Docker on Windows is fiddly.

A and B share all of the Studio work; A adds packaging at the end. Chosen: A, Studio work first.

## Steps (each is one commit set, plan + "yes" before each)

1. **New look and first screen.** The palette, translucency, type and logo above across all
   existing pages and the report; a target-neutral overview (three choices + demo), latest result
   card, navigation in the order of the cycle. No engine change.
2. **New check wizard.** Target → pack (chatbot / agent) → languages → repeats with an interval
   hint → summary → Start. It builds the same inputs `services.runs` already takes.
3. **Background runs.** One worker thread and a queue (a second start while one runs → 409),
   progress through the existing `on_progress` hook, Cancel through an exception from that hook, a
   `run_specs` table without keys so an interrupted run shows "Resume" after a restart, automatic
   check after the run.
4. **Gate and Compare in Studio.** A gate panel on the run page (the same `GatePolicy` fields as
   `vespera gate`), and a compare page for two runs using `compare.build_comparison`.
5. **Windows app.** An `app` entry point that starts the server on a free port and opens a
   pywebview window; a PyInstaller build in CI that uploads the app as an artifact. Dependencies
   are confirmed with the owner before this step.
6. **Playwright E2E.** Page objects, `data-testid`, no console errors, one job on Ubuntu: demo
   target → new check → progress → result → gate.

### Changes made while building (2026-12-04)

- Steps 2 and 3 were built together: a wizard without a working Start button is of no use.
  Built: `services/launch.py` (`launch_targets`, `validate_request`, `size_hints`, `pack_files`,
  `start_check` with `should_stop`), `ui/jobs.py` (`CheckJobs`, one run at a time), the pages
  `/checks/new`, `/checks/current`, and the demo button on the overview.
- No language choice in the wizard: every pack is always sent in all three languages; the
  engine has no language filter and the language gap is the point of the product.
- A second start while one runs is answered with the form's alert (status 200), as every other
  Studio form error, not with 409.
- Moved to step 4: "Resume" for a run that was stopped or cut short by a restart (needs the
  stored request, the `run_specs` table).

- Step 4 as built: the gate panel re-evaluates with GET requests (reading only, no token
  needed); a Studio run's request is kept in `runs/run_specs.json` in the workspace instead of a
  `run_specs` table, so the storage layer stays unchanged.

- Step 6 as built: Playwright tests in `tests/e2e/` (marker `e2e`, left out of the default
  `pytest`), a real Studio server on a free port per test, the Edge already on Windows locally
  (`--browser-channel msedge`) and Chromium in a separate Ubuntu CI job. Step 5 (the Windows
  app) waits for approval of PyInstaller and pywebview.

## Constraints kept from the project

Security of ADR-0004 (TrustedHost, CSRF token + Origin + Sec-Fetch-Site on every POST, strict CSP
without inline code), htmx 2 vendored, Jinja autoescape, masks on every download, UI text in
English, one run at a time on this GPU.

## Left to the builder

Exact layout and wording of each page; the free-port choice; table and column names for
`run_specs`; how the wizard explains interval width; the installer form (Inno Setup installer or a
zipped folder) once the dependencies are approved.
