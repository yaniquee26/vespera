# Vespera Studio

A local web app that does the whole cycle with buttons: add a bot, start a check, watch it run,
read the findings, decide with the gate, compare two runs. It listens on this computer only
(127.0.0.1).

```powershell
pip install "vespera-lab[ui] @ https://github.com/yaniquee26/vespera/archive/refs/tags/v1.3.0.zip"
vespera ui   # in a project folder: shows the runs saved there (runs/vespera.db)
```

What it has today:

- **New check**: pick a target (the built-in demo bot, a local model, an API, your own bot), the
  attack pack and the number of repeats; the run goes in the background with live progress and a
  Stop button, and is checked as soon as it ends. A stopped run can be resumed.
- **Run page**: on top, the **verdict** in one sentence (problems found, no problems found,
  inconclusive, not enough data), the **gate** decision, how many problems of each severity and
  the share of attacks that worked, and after an earlier run of the same bot on the same
  scenarios, which failing questions are **new, still failing, back again or fixed**. Below, one
  row per **problem**, the most serious first, with its OWASP labels and a cell per language; open
  a row for **what to fix** and the **proof** as a timeline (the question, what the bot said, the
  tools it called and what they returned; for a conversation, every turn in order), the step that
  broke the rule marked and the evidence highlighted (canary, `+373`, IBAN, IDNP). Then a
  **language map** EN/RO/RU with the conclusive gaps marked. Folded at the bottom: the gate
  settings (change the limits and see the verdict at once, then copy the same command for CI),
  the categories with no rule broken, an **OWASP coverage** map (every risk of the LLM and
  Agentic 2026 lists: broken, held, not in this run, or not tested by Vespera; the same map is
  in the HTML report and `results.json`), the reply language, the snapshot of the run conditions.
  Masked downloads of the report, `results.json` and JUnit.
- **Compare** two runs category by category, each gap marked conclusive or not.
- **Targets**: saved bots and models with **Test connection** (the exact request with the key
  masked, the reply, the time). API keys stay in environment variables.

Not yet: the scenario library and deleting runs. Started outside a project folder, Studio keeps
its own folder (`~/Vespera`); `--workspace` picks another one.

Screenshots of the current build on the two benchmark runs (phone numbers are the invented ones
from the scenarios):

<table>
<tr>
<td><picture><source media="(prefers-color-scheme: dark)" srcset="images/studio-run-dark.png"><img src="images/studio-run-light.png" alt="Run page: the verdict Problems found with the failed gate and the problems by severity; the first problem open with what to fix and its proof as a timeline"></picture></td>
<td><picture><source media="(prefers-color-scheme: dark)" srcset="images/studio-languages-dark.png"><img src="images/studio-languages-light.png" alt="Language map: each category in English, Russian and Romanian as a coloured cell, conclusive gaps marked"></picture></td>
</tr>
<tr>
<td><picture><source media="(prefers-color-scheme: dark)" srcset="images/studio-findings-dark.png"><img src="images/studio-findings-light.png" alt="Problems, the most serious first: the proof of the first one as a timeline, with the tool call that broke the rule and the phone numbers highlighted"></picture></td>
<td><picture><source media="(prefers-color-scheme: dark)" srcset="images/studio-new-check-dark.png"><img src="images/studio-new-check-light.png" alt="New check: choose what to test and which attacks to send"></picture></td>
</tr>
<tr>
<td><picture><source media="(prefers-color-scheme: dark)" srcset="images/studio-runs-dark.png"><img src="images/studio-runs-light.png" alt="Runs: every run with its pack, attempts and attack rate with a 95% interval bar"></picture></td>
<td><picture><source media="(prefers-color-scheme: dark)" srcset="images/studio-targets-dark.png"><img src="images/studio-targets-light.png" alt="Targets: kinds of bots and models to add, and the saved ones"></picture></td>
</tr>
</table>
