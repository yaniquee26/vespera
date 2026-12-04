# Studio step 1: new look and a target-neutral first screen — plan

**Goal:** Studio and the HTML report take the look of the design concept (achromatic, translucent,
one blue accent, planet logo), and the first screen stops leaning on Ollama.

**Spec:** `docs/superpowers/specs/2026-12-04-studio-app-design.md` (sections "The rule that comes
first", "Look", step 1).

## Global constraints

- No engine change; CLI output unchanged byte for byte; `ruff`, `mypy src`, `pytest` green.
- No inline `style=` or `<script>` in templates (existing test); CSP unchanged; no web fonts.
- Report and Studio colour tokens stay identical (`test_studio_uses_the_same_colours_as_the_report`).
- Accent `#7CC4FF` (from `docs/images/logo.svg`); text contrast WCAG AA in both themes.

## Review focus

- Browsers without `backdrop-filter`: surfaces must still be opaque enough to read.
- Light theme (system setting): accent text must stay readable on white → deeper blue there.
- Primary button text on the light-blue accent must be dark, not white.
- Narrow window (< 760 px): menu becomes a top bar, as today.
- An empty workspace: overview shows no "latest run" card and still offers the demo.

## Tasks

### Task 1: Palette and glass

- Modify `src/vespera/report_template.py:10-20` and `src/vespera/ui/static/vespera.css:3-17`:
  same new values for every shared token (light block, dark block). Studio-only tokens:
  `--glass`, `--glass-strong`, `--glow`, `--on-accent`.
- CSS: soft blue glow on the body background; sidebar, panels, KPIs, cards translucent with
  `backdrop-filter: blur(...) saturate(...)` and hairline borders; system font stack led by
  `"SF Pro Text", "Segoe UI Variable Text"`; lighter, larger headings; primary button uses
  `--on-accent`.
- Test: existing token test passes; new `test_primary_button_text_is_dark_on_the_accent`
  (css contains `--on-accent` and `.button.primary` uses it).

### Task 2: Logo

- Replace `src/vespera/ui/static/logo.svg` with the planet mark (from `docs/images/logo.svg`);
  brand text `vespera` with `Studio` muted, as in the concept.
- Test: existing `/static/logo.svg` content-type test; new assertion that the served logo
  contains `#7CC4FF`.

### Task 3: Target-neutral overview

- `views.overview_view` returns targets in the order http → openai → ollama → mock → demo
  (`OVERVIEW_ORDER`), and `latest: RunRow | None` from `services.runs.list_runs`.
- `overview.html`: hero with one sentence and a "Try the demo" call; three equal cards for the
  real targets (bot by URL, API model, local model), demo and mock as a smaller row; a latest-run
  card linking to `/runs/{id}` when there is one; the "Start a run" block keeps the commands but
  leads with `vespera test demo` and an API target, and says starting from Studio comes next.
- Tests: `test_overview_puts_your_own_bot_first`, `test_overview_shows_the_latest_run`,
  `test_overview_without_runs_has_no_latest_card`.

### Task 4: Guard the rule "UI never harms the engine"

- New `tests/test_architecture.py::test_studio_does_not_run_or_judge_on_its_own`: no module under
  `src/vespera/ui/` imports `vespera.runner`, `vespera.agent_runner`, `vespera.stats`,
  `vespera.findings`, `vespera.snapshot` or `vespera.cli` (parsed with `ast`).
- Spec wording updated to this exact list (it is what the code already respects).

### Task 5: Verify and ship

- `ruff check . --no-cache`, `mypy src`, `pytest`; screenshots of overview, run, targets in both
  themes with headless Edge; CLI byte check not needed (no CLI file touched) — confirm with
  `git diff --stat` that `cli.py` and engine modules are untouched except `report_template.py`
  tokens.
- Commit spec + plan + code, push, check CI.
