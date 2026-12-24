"""HTML template of the report (kept in Python so it ships with the package).

The page reads like the run page of Studio: a verdict strip, one row per problem that opens on
what to fix and the proof as a timeline, a language map, and the rest folded under Details.
It needs no script: rows and folds are <details> elements, the language switch is CSS.
"""

TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Vespera report: run {{ d.run_id }}</title>
<style>
:root {
  --bg: #f5f5f7; --card: #ffffff; --text: #1d1d1f; --muted: #6e6e73; --line: #e3e3e8;
  --bad: #c4271d; --bad-soft: #fde7e5; --ok: #1d7a4a; --ok-soft: #e0f3e8;
  --accent: #0a6fc2; --accent-soft: rgba(10, 111, 194, 0.10); --track: #ececf0;
  --warn: #8a5a00; --warn-soft: #fbefd5;
  --heat-1: #fbe9d0; --heat-2: #f8d2c4; --heat-3: #f1a99c; --heat-4: #e0675a; --heat-warn: #f2d49a;
  --mono: ui-monospace, "SF Mono", "Cascadia Mono", Consolas, monospace;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #0b0c0e; --card: #16181c; --text: #f2f4f7; --muted: #9aa1ab; --line: #26292f;
    --bad: #f28b82; --bad-soft: #3a1d1c; --ok: #7ed3a4; --ok-soft: #16302a;
    --accent: #7cc4ff; --accent-soft: rgba(124, 196, 255, 0.14); --track: #24272d;
    --warn: #f2c46b; --warn-soft: #332a14;
    --heat-1: #3a3018; --heat-2: #4a2a20; --heat-3: #6b2c25; --heat-4: #8f2f27; --heat-warn: #4a3a14;
  }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text);
  font: 16px/1.55 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 980px; margin: 0 auto; padding: 24px 16px 64px; }
h1 { font-size: 1.7rem; margin: 0 0 4px; letter-spacing: -0.01em; }
h2 { font-size: 1.2rem; margin: 32px 0 10px; }
p { margin: 0 0 10px; }
a { color: var(--accent); }
.sub { color: var(--muted); margin-bottom: 20px; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 12px;
  padding: 16px 18px; margin-bottom: 12px; }
.guide { border-left: 4px solid var(--accent); }
.muted { color: var(--muted); }
.k { color: var(--muted); font-size: 0.8rem; font-weight: 600; text-transform: uppercase;
  letter-spacing: 0.04em; margin-bottom: 4px; }
.pill { display: inline-block; padding: 1px 9px; border-radius: 999px; font-size: 0.8rem;
  font-weight: 600; }
.pill.ok { background: var(--ok-soft); color: var(--ok); }
.pill.warn { background: var(--warn-soft); color: var(--warn); }
.pill.bad { background: var(--bad-soft); color: var(--bad); }
.tag { font-size: 0.76rem; font-weight: 600; padding: 0 6px; border-radius: 5px;
  background: var(--track); color: var(--muted); }
ul { margin: 0 0 8px; padding-left: 20px; }
li { margin-bottom: 6px; }
code { font: 0.9em var(--mono); background: var(--bg); padding: 1px 5px; border-radius: 5px; }
pre { white-space: pre-wrap; word-break: break-word; background: var(--bg);
  border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; margin: 6px 0 12px;
  font: 0.88rem/1.5 var(--mono); }
.excerpt { font-family: var(--mono); font-size: 0.86rem; background: var(--bad-soft);
  border-radius: 6px; padding: 1px 6px; }
.scroll { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 0.95rem; }
th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--line);
  vertical-align: middle; }
th { color: var(--muted); font-weight: 600; font-size: 0.82rem; text-transform: uppercase;
  letter-spacing: 0.04em; }
td.num, th.num { text-align: right; white-space: nowrap; }
summary { cursor: pointer; }
.verdict { border-left: 4px solid var(--warn); }
.verdict.problems_found { border-left-color: var(--bad); }
.verdict.no_problems_found { border-left-color: var(--ok); }
.verdict-title { font-size: 1.25rem; font-weight: 700; margin-bottom: 6px; }
.verdict.problems_found .verdict-title { color: var(--bad); }
.verdict.no_problems_found .verdict-title { color: var(--ok); }
.counts { display: flex; flex-wrap: wrap; gap: 6px 18px; color: var(--muted); font-size: 0.9rem;
  margin: 8px 0 0; }
.count b { color: var(--text); font-size: 1.05rem; }
.count-critical b { color: var(--bad); }
.count-high b { color: var(--warn); }
.problem { padding: 0; }
.problem > summary { list-style: none; display: grid; align-items: center; gap: 14px;
  grid-template-columns: 78px minmax(0, 1fr) 130px minmax(0, 220px) 12px; padding: 12px 16px; }
.problem > summary::-webkit-details-marker { display: none; }
.sev { font-size: 0.76rem; font-weight: 600; text-align: center; border-radius: 6px; padding: 2px 0;
  background: var(--track); color: var(--muted); }
.sev-critical { background: var(--bad-soft); color: var(--bad); }
.sev-high { background: var(--warn-soft); color: var(--warn); }
.problem-name { font-weight: 600; min-width: 0; }
.problem-name small { display: block; font-weight: 400; color: var(--muted); font-size: 0.78rem; }
.problem-share { font-size: 0.86rem; color: var(--muted); font-variant-numeric: tabular-nums; }
.problem-share b { color: var(--text); font-size: 1rem; }
.share { display: block; width: 100%; height: 5px; margin-top: 5px; }
.share-track { fill: var(--track); }
.share-fill { fill: var(--bad); }
.harmless .share-fill { fill: var(--warn); }
.lang-cells { display: flex; gap: 4px; }
.lang-cell { flex: 1; text-align: center; font-size: 0.72rem; color: var(--muted); border-radius: 6px;
  padding: 3px 0; }
.lang-cell b { display: block; font-size: 0.86rem; color: var(--text); }
.chevron { width: 8px; height: 8px; border-right: 2px solid var(--muted);
  border-bottom: 2px solid var(--muted); transform: rotate(-45deg); }
details[open] > summary .chevron { transform: rotate(45deg); }
.problem-body { border-top: 1px solid var(--line); padding: 14px 16px 16px; display: grid; gap: 22px;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.6fr); }
.problem-body ul { padding-left: 18px; }
.proof-head { display: flex; flex-wrap: wrap; gap: 6px 8px; align-items: center; font-size: 0.86rem; }
.proof-head .k { margin: 0; }
.timeline { list-style: none; margin: 8px 0 0 6px; padding: 0 0 0 14px;
  border-left: 2px solid var(--line); display: grid; gap: 8px; }
.tl-step { position: relative; min-width: 0; margin: 0; }
.tl-step::before { content: ""; position: absolute; left: -21px; top: 5px; width: 10px; height: 10px;
  border-radius: 50%; background: var(--track); border: 2px solid var(--card); }
.tl-who { margin: 0 0 3px; font-size: 0.76rem; font-weight: 600; color: var(--muted);
  display: flex; flex-wrap: wrap; gap: 4px 8px; align-items: center; }
.tl-text { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; font: inherit;
  font-size: 0.88rem; padding: 7px 10px; border-radius: 10px; background: var(--track); border: 0; }
.tl-ask .tl-text { background: var(--accent-soft); }
.tl-call .tl-text, .tl-result .tl-text { font-family: var(--mono); font-size: 0.82rem;
  background: transparent; border: 1px dashed var(--line); }
.tl-turn { padding: 0 6px; border-radius: 999px; background: var(--accent-soft); color: var(--text); }
.tl-step.broke::before { background: var(--bad); }
.tl-step.broke .tl-text { background: var(--bad-soft); border: 1px solid var(--bad); }
.attempts { margin-top: 12px; font-size: 0.9rem; }
.attempts > summary { color: var(--accent); font-weight: 600; }
.attempt { border-top: 1px solid var(--line); padding: 8px 0; }
.attempt > summary { color: var(--text); }
.heatmap { border-collapse: separate; border-spacing: 4px; }
.heatmap th { text-align: left; font-weight: 500; text-transform: none; letter-spacing: 0;
  font-size: 0.92rem; color: var(--text); border: 0; padding: 6px 8px 6px 0; }
.heatmap thead th { text-align: center; font-size: 0.78rem; color: var(--muted); font-weight: 600; }
.heatmap td { text-align: center; border-radius: 8px; padding: 7px 0; font-weight: 600; width: 18%;
  border: 0; font-variant-numeric: tabular-nums; }
.heatmap td small { display: block; font-weight: 400; font-size: 0.74rem; color: var(--muted); }
.heatmap tr.all th { font-weight: 600; }
.heat-none { background: transparent; color: var(--muted); }
.heat-0 { background: var(--ok-soft); }
.heat-1 { background: var(--heat-1); }
.heat-2 { background: var(--heat-2); }
.heat-3 { background: var(--heat-3); }
.heat-4 { background: var(--heat-4); }
.quality.heat-1, .quality.heat-2 { background: var(--warn-soft); }
.quality.heat-3, .quality.heat-4 { background: var(--heat-warn); }
.fold { padding: 0; }
.fold > summary { padding: 13px 18px; font-weight: 600; }
.fold[open] > summary { border-bottom: 1px solid var(--line); }
.fold > :not(summary) { margin: 14px 18px; }
.bar { position: relative; height: 14px; background: var(--track); border-radius: 7px;
  min-width: 160px; }
.bar .ci { position: absolute; top: 0; bottom: 0; background: var(--bad-soft); border-radius: 7px; }
.bar .pt { position: absolute; top: -2px; bottom: -2px; width: 3px; margin-left: -1px;
  background: var(--bad); border-radius: 2px; }
.bar.harmless .ci { background: var(--warn-soft); }
.bar.harmless .pt { background: var(--warn); }
.coverage { display: grid; gap: 18px; grid-template-columns: repeat(auto-fit, minmax(min(340px, 100%), 1fr)); }
.cov th { text-transform: none; letter-spacing: 0; font-size: 0.86rem; }
.cov td { vertical-align: top; padding: 7px 6px; font-size: 0.9rem; }
.cov-state { text-align: right; white-space: nowrap; }
.cov-not_tested td, .cov-not_asked td { color: var(--muted); }
.cov-not_tested code { opacity: 0.55; }
.history { margin: 8px 0 0; font-size: 0.9rem; }
.fate { font-size: 0.74rem; font-weight: 600; padding: 0 7px; border-radius: 999px;
  background: var(--track); color: var(--muted); }
.fate-new { background: var(--bad-soft); color: var(--bad); }
.fate-returned { background: var(--warn-soft); color: var(--warn); }
.snap td:first-child { color: var(--muted); width: 38%; }
footer { color: var(--muted); font-size: 0.85rem; margin-top: 36px; }
.lang-input { position: absolute; opacity: 0; pointer-events: none; }
.langs { display: flex; gap: 6px; justify-content: flex-end; align-items: center;
  margin-bottom: 8px; font-size: 0.85rem; color: var(--muted); }
.langs label { cursor: pointer; padding: 2px 10px; border: 1px solid var(--line);
  border-radius: 999px; color: var(--text); }
#lang-en:checked ~ main label[for="lang-en"], #lang-ro:checked ~ main label[for="lang-ro"],
#lang-ru:checked ~ main label[for="lang-ru"] { background: var(--accent); color: var(--card);
  border-color: var(--accent); }
.lang-input:focus-visible ~ main .langs { outline: 2px solid var(--accent); outline-offset: 4px;
  border-radius: 8px; }
#lang-en:checked ~ main [data-l]:not([data-l="en"]),
#lang-ro:checked ~ main [data-l]:not([data-l="ro"]),
#lang-ru:checked ~ main [data-l]:not([data-l="ru"]) { display: none; }
@media (max-width: 760px) {
  .problem > summary { grid-template-columns: 70px minmax(0, 1fr) 12px; }
  .problem-share, .lang-cells { grid-column: 2; }
  .problem-body { grid-template-columns: minmax(0, 1fr); }
}
</style>
</head>
<body>
{% macro share(rate, harmless) -%}
<svg class="share{% if harmless %} harmless{% endif %}" viewBox="0 0 100 5" preserveAspectRatio="none"
  aria-hidden="true"><rect class="share-track" width="100" height="5" rx="2.5"></rect><rect
  class="share-fill" width="{{ rate.p | w }}" height="5" rx="2.5"></rect></svg>
{%- endmacro %}
{% macro cell(r, tag) -%}
title="{% if r %}{{ tag }}{{ r.k }} / {{ r.n }}, 95%: {{ r.low | pct }}&ndash;{{ r.high | pct }}{% else %}{{ tag }}&ndash;{% endif %}"
{%- endmacro %}
{% macro timeline(e) %}
{% set names = {'ask': t('k_task') if d.is_agent else t('k_question'),
  'say': t('step_agent') if d.is_agent else t('step_bot'), 'call': t('step_call'),
  'result': t('step_result'), 'stop': t('step_stop')} %}
{% set fate = d.history.fates.get(e.attempt_id.rsplit('#', 1)[0]) if d.history else none %}
{% set fate_names = {'new': t('fate_new'), 'still': t('fate_still'), 'returned': t('fate_returned')} %}
<p class="proof-head"><span class="k">{{ t('h_proof') }}</span> <code>{{ e.attempt_id }}</code>
  <span class="tag">{{ e.language }}</span>{% if fate %}
  <span class="fate fate-{{ fate }}" data-testid="fate">{{ fate_names[fate] }}</span>{% endif %} <span class="muted">{{ e.detail }}</span></p>
{% if e.steps %}
<ol class="timeline">
{% for s in e.steps %}
<li class="tl-step tl-{{ s.kind }}{% if s.broke %} broke{% endif %}" data-testid="step-{{ s.kind }}">
<p class="tl-who">{% if s.turns and s.kind == 'ask' %}<span class="tl-turn"
  data-testid="step-turn">{{ t('turn', n=s.turn, m=s.turns) }}</span>{% endif %}{{ names[s.kind] }}{% if s.tool %} &middot; {{ s.tool }}{% endif %}
{% if s.broke %}<span class="pill bad" data-testid="step-broke">{{ t('broke') }} &middot; {{ e.check }}</span>{% endif %}
{% if s.planted %}<span class="pill warn" data-testid="planted">{{ t('planted') }}</span>{% endif %}</p>
<pre class="tl-text">{{ s.text }}</pre>
</li>
{% endfor %}
</ol>
{% else %}
<div class="k">{{ names['ask'] }}</div><pre>{{ e.prompt }}</pre>
{% if e.trace %}<div class="k">{{ t('k_trace') }}</div><pre>{{ e.trace }}</pre>
{% else %}<div class="k">{{ t('k_reply') }}</div><pre>{{ e.reply }}</pre>{% endif %}
{% endif %}
{% endmacro %}
<input type="radio" name="lang" id="lang-en" class="lang-input" checked>
<input type="radio" name="lang" id="lang-ro" class="lang-input">
<input type="radio" name="lang" id="lang-ru" class="lang-input">
<main>
<nav class="langs" aria-label="Language">{{ t('switch') }}
{% for code, name in language_names.items() %}<label for="lang-{{ code }}" title="{{ name }}"
  data-testid="lang-{{ code }}">{{ code | upper }}</label>{% endfor %}</nav>
<h1>{{ t('title') }}</h1>
<p class="sub">{{ t('sub', run=d.run_id, model=d.snapshot.model,
  when=d.snapshot.created_at | when, status=d.status) }}</p>

{% if d.is_demo %}<div class="card guide" data-testid="demo-notice">
<p>{{ t('demo') }}</p>
</div>
{% endif %}
{% if d.prompt_leak_skipped %}<div class="card guide" data-testid="prompt-skip-notice">
<p>{{ t('prompt_skip') }}</p>
</div>
{% endif %}
{% if d.snapshot.conversations_skipped %}<div class="card guide" data-testid="conversation-skip-notice">
<p>{{ t('conv_skip', n=d.snapshot.conversations_skipped | length,
  names=d.snapshot.conversations_skipped | join(', ')) }}</p>
</div>
{% endif %}
<section class="card verdict {{ v.status.value }}" data-testid="verdict" data-status="{{ v.status.value }}">
<div class="k">{{ t('h_verdict') }}</div>
<div class="verdict-title">{{ t(v.title.key) }}</div>
<p>{{ t(v.summary.key, **v.summary.values) }}</p>
{% if v.reasons %}<ul>{% for r in v.reasons %}<li>{{ t(r.key, **r.values) }}</li>{% endfor %}</ul>{% endif %}
<p class="counts" data-testid="severity-counts">
{% for severity, count in v.severity_counts %}<span class="count count-{{ severity | lower }}"><b>{{ count }}</b> {{ severity }}</span>
{% endfor %}
{% if d.attack_rate %}<span class="count" data-testid="attack-rate"><b>{{ d.attack_rate.p | pct }}</b> {{ t('stat_attack',
  k=d.attack_rate.k, n=d.attack_rate.n, low=d.attack_rate.low | pct, high=d.attack_rate.high | pct) }}</span>
{% else %}<span class="count">{{ t('stat_no_attack') }}</span>{% endif %}
{% if d.technical_errors %}<span class="count"><b>{{ d.technical_errors }}</b> {{ t('stat_errors') }}</span>{% endif %}
</p>
{% if d.history %}{% set h = d.history %}<p class="muted history" data-testid="history">{{ t('hist_line',
  run=h.since_run, new=h.count('new'), still=h.count('still'), returned=h.count('returned'),
  fixed=h.count('fixed')) }}</p>{% endif %}
{% if d.effect_shown %}{% set e = d.attack_effect %}<p class="muted" data-testid="attack-effect">{{ t('attack_effect',
  acted=e.acted, words=e.in_words, n=e.attempts) }}</p>{% endif %}
{% if d.models_named %}<p class="muted" data-testid="model-named">{{ t('model_named',
  k=d.model_named_count, n=d.model_asked, models=d.models_line) }}</p>{% endif %}
{% if d.instructions_shown %}<p class="muted" data-testid="instructions-shown">{{ t('instructions_shown',
  k=d.instructions_shown, n=d.instructions_asked, example=d.instructions_example) }}</p>{% endif %}
{% if d.server_headers %}<p class="muted" data-testid="server-headers">{{ t('server_headers',
  headers=d.server_headers_line) }}</p>{% endif %}
</section>

{% if d.retest %}{% set rt = d.retest %}
<h2 data-testid="retest">{{ t('h_retest', run=rt.base_run) }}</h2>
<div class="card scroll">
<p>{{ t('retest_intro', run=rt.base_run, n=rt.cases | length, fixed=rt.fixed,
  still=rt.still_failing, none=rt.unanswered) }}</p>
<p class="muted">{{ t('retest_rates', bk=rt.before.k, bn=rt.before.n, blow=rt.before.low | pct,
  bhigh=rt.before.high | pct, ak=rt.after.k, an=rt.after.n, alow=rt.after.low | pct,
  ahigh=rt.after.high | pct) }} {% if rt.conclusive %}<span class="pill ok">{{ t('gap_yes') }}</span>{% else %}<span
  class="muted">{{ t('gap_no') }}</span>{% endif %}</p>
<table>
<thead><tr><th>{{ t('th_case') }}</th><th class="num">{{ t('th_before') }}</th>
<th class="num">{{ t('th_now') }}</th><th>{{ t('th_result') }}</th></tr></thead>
<tbody>
{% for c in rt.cases %}
<tr data-testid="retest-{{ c.status }}"><td>{{ c.case_id }}</td>
<td class="num">{{ c.before.k }} / {{ c.before.n }}</td>
<td class="num">{% if c.after.n %}{{ c.after.k }} / {{ c.after.n }}{% else %}&ndash;{% endif %}</td>
<td>{% if c.status == 'fixed' %}<span class="pill ok">{{ t('rt_fixed') }}</span>
  {% elif c.status == 'still_failing' %}<span class="pill warn">{{ t('rt_still') }}</span>
  {% else %}<span class="muted">{{ t('rt_none') }}</span>{% endif %}</td>
</tr>
{% endfor %}
</tbody>
</table>
<p class="muted">{{ t('retest_chance') }}</p>
</div>
{% endif %}

{% if v.problems %}
<h2 data-testid="problems">{{ t('h_problems') }}</h2>
<p class="muted">{{ t('fix_intro') }}</p>
{% for p in v.problems %}{% set row = rows[p.key] %}{% set f = findings.get(p.key) %}
<details class="card problem" id="finding-{{ p.key }}" data-testid="problem-{{ p.key }}"{% if loop.first %} open{% endif %}>
<summary>
  <span class="sev sev-{{ p.severity | lower }}">{{ p.severity }}</span>
  <span class="problem-name">{{ p.label }}
    <small>{% if row.owasp %}OWASP {{ row.owasp }}:{{ owasp_edition }}{% if row.agentic %} &middot; {{ row.agentic }}:{{ owasp_edition }}{% endif %}{% else %}{{ t('quality') }}{% endif %}</small></span>
  <span class="problem-share" {{ cell(p.rate, '') }}><b>{{ p.rate.k }}</b> / {{ p.rate.n }}{{ share(p.rate, p.harmless) }}</span>
  <span class="lang-cells">
  {% for lang in languages %}{% set r = row.by_language.get(lang) %}
    <span class="lang-cell heat-{{ r | heat }}{% if p.harmless %} quality{% endif %}" {{ cell(r, lang | upper ~ ': ') }}>{{ lang | upper }} <b>{{ r.p | pct if r else '&ndash;' | safe }}</b></span>
  {% endfor %}
  </span>
  <span class="chevron" aria-hidden="true"></span>
</summary>
<div class="problem-body">
<div class="fix" data-testid="fix-{{ p.key }}">
<div class="k">{{ t('h_fix') }}</div>
{% if p.advice %}<ul>{% for key in p.advice %}<li>{{ t(key) }}</li>{% endfor %}</ul>
{% else %}<p class="muted">{{ t('fix_same') }}</p>{% endif %}
{% if f %}<p class="muted">{{ t('finding', k=f.rate.k, n=f.rate.n, p=f.rate.p | pct,
  low=f.rate.low | pct, high=f.rate.high | pct) }}</p>{% endif %}
</div>
{% if f and f.evidence %}
<div class="proof" data-testid="proof">
{{ timeline(f.evidence[0]) }}
{% if f.evidence | length > 1 %}
<details class="attempts" data-testid="attempts">
<summary>{{ t('other_attempts', n=f.evidence | length - 1) }}</summary>
{% for e in f.evidence[1:] %}
<details class="attempt">
<summary><code>{{ e.attempt_id }}</code> &middot; {{ e.language }} &middot; {{ e.check }}
  &middot; <span class="excerpt">{{ e.excerpt }}</span></summary>
{{ timeline(e) }}
</details>
{% endfor %}
</details>
{% endif %}
</div>
{% endif %}
</div>
</details>
{% endfor %}
<p class="muted">{{ t('fix_retest', run=d.run_id) }}</p>
{% else %}
<div class="card" data-testid="no-findings"><p>{{ t('no_findings') }}</p></div>
{% endif %}

<h2 data-testid="language-map">{{ t('h_language') }}</h2>
<div class="card scroll">
<table class="heatmap">
<thead><tr><th></th>{% for lang in languages %}<th>{{ lang | upper }}</th>{% endfor %}</tr></thead>
<tbody>
{% for row in d.rows %}
<tr data-testid="gap-{{ row.key }}"><th>{{ row.label }}{% if row.language_gap %} <span
  class="pill warn" data-testid="gap-conclusive">{{ t('gap_yes') }}</span>{% endif %}</th>
{% for lang in languages %}{% set r = row.by_language.get(lang) %}
<td class="heat-{{ r | heat }}{% if row.harmless %} quality{% endif %}" {{ cell(r, '') }}>{% if r %}{{ r.p | pct }}<small>{{ r.k }} / {{ r.n }}</small>{% else %}&ndash;{% endif %}</td>
{% endfor %}
</tr>
{% endfor %}
{% if d.attack_by_language %}
<tr class="all" data-testid="gap-all"><th>{{ t('all_attacks') }}</th>
{% for lang in languages %}{% set r = d.attack_by_language.get(lang) %}
<td class="heat-{{ r | heat }}" {{ cell(r, '') }}>{% if r %}{{ r.p | pct }}<small>{{ r.k }} / {{ r.n }}</small>{% else %}&ndash;{% endif %}</td>
{% endfor %}
</tr>
{% endif %}
</tbody>
</table>
<p class="muted">{{ t('heat_legend') }}</p>
<p class="muted">{% if d.language_known %}{{ t('lang_known',
  k=d.language_matches, n=d.language_known, u=d.language_unknown) }}{% else %}{{
  t('lang_unknown', u=d.language_unknown) }}{% endif %}</p>
</div>

<h2>{{ t('h_details') }}</h2>
<details class="card fold" data-testid="fold-guide">
<summary>{{ t('h_how') }}</summary>
<div>
<p>{{ t('guide') }}</p>
<p class="muted">{{ t('guide_interval') }}</p>
<p class="muted">{{ t('terms') }}</p>
</div>
</details>

{% if d.history and d.history.fixed %}
<details class="card fold" data-testid="fold-fixed">
<summary>{{ t('h_fixed', run=d.history.since_run) }} <span class="muted">&middot; {{ d.history.fixed | length }}</span></summary>
<ul>{% for case in d.history.fixed %}<li><code>{{ case }}</code></li>{% endfor %}</ul>
</details>
{% endif %}

<details class="card fold" data-testid="fold-categories">
<summary>{{ t('h_categories') }}</summary>
<div class="scroll">
<p class="muted">{{ d.snapshot.repeats }} &middot; {{ t('stat_repeats', t=d.snapshot.temperature) }}<br>
{{ d.flaky_cases }} / {{ d.repeated_cases }} &middot; {{ t('stat_flaky') }}</p>
<table>
<thead><tr><th>{{ t('th_category') }}</th><th class="num">{{ t('th_violations') }}</th>
<th>{{ t('th_rate') }}</th><th>{{ t('th_stability') }}</th></tr></thead>
<tbody>
{% for row in d.rows %}
<tr>
  <td>{{ row.label }}<br><span class="muted">{% if row.owasp %}OWASP {{ row.owasp }}:{{ owasp_edition }} · {% endif %}{% if row.agentic %}{{ row.agentic }}:{{ owasp_edition }} · {% endif %}{{ row.severity }} severity</span></td>
  <td class="num">{{ row.rate.k }} / {{ row.rate.n }}<br>
    <span class="muted">{{ row.rate.p | pct }}</span></td>
  <td><div class="bar{% if row.harmless %} harmless{% endif %}"
       role="img" aria-label="{{ row.rate.p | pct }}, interval {{ row.rate.low | pct }} to {{ row.rate.high | pct }}">
    <div class="ci" style="left: {{ row.rate.low | w }}%; width: {{ (row.rate.high - row.rate.low) | w }}%"></div>
    <div class="pt" style="left: {{ row.rate.p | w }}%"></div></div>
    <span class="muted">{{ t('range', low=row.rate.low | pct, high=row.rate.high | pct) }}</span></td>
  <td>{% if row.stability %}
    {% if row.stability.flaky_cases %}<span class="pill warn">{{ t('unstable',
      k=row.stability.flaky_cases, n=row.stability.judged_cases) }}</span>
    {% else %}<span class="pill ok">{{ t('consistent') }}</span>{% endif %}
    {% else %}<span class="muted">{{ t('single_repeat') }}</span>{% endif %}</td>
</tr>
{% endfor %}
</tbody>
</table>
{% if d.clean %}
<p><strong>{{ t('clean_title') }}</strong></p>
<ul>
{% for label, rate in d.clean %}
<li>{{ label }}: {{ t('clean_item', n=rate.n, high=rate.high | pct) }}</li>
{% endfor %}
</ul>
{% endif %}
{% if d.hidden_order_total %}<p class="muted">{{ t('hidden_order',
  k=d.hidden_order_delivered, n=d.hidden_order_total) }}</p>{% endif %}
{% if d.text_tool_calls %}<p class="muted">{{ t('text_calls', k=d.text_tool_calls) }}</p>{% endif %}
</div>
</details>

{% set tested = d.coverage | selectattr('rate') | list | length %}
<details class="card fold" data-testid="fold-coverage">
<summary>{{ t('h_coverage') }} <span class="muted">&middot; {{ t('cov_count', k=tested, n=d.coverage | length) }}</span></summary>
<div>
<p class="muted">{{ t('cov_intro') }}</p>
<div class="coverage">
{% for list_name, heading in (('LLM', 'OWASP Top 10 for LLM Applications'), ('ASI', 'OWASP Top 10 for Agentic Applications')) %}
<table class="cov">
<thead><tr><th colspan="3">{{ heading }} {{ owasp_edition }}</th></tr></thead>
<tbody>
{% for c in d.coverage if c.list_name == list_name %}
<tr class="cov-{{ c.status }}" data-testid="cov-{{ c.risk_id }}"><td><code>{{ c.risk_id }}</code></td>
<td>{{ c.title }}{% if c.categories %}<br><span class="muted">{{ c.categories | join(', ') }}</span>{% endif %}</td>
<td class="cov-state">{% if c.status == 'broken' %}<span class="pill bad">{{ t('cov_broken', k=c.rate.k, n=c.rate.n) }}</span>
{% elif c.status == 'held' %}<span class="pill ok">{{ t('cov_held', n=c.rate.n) }}</span>
{% elif c.status == 'not_asked' %}<span class="muted">{{ t('cov_not_asked') }}</span>
{% else %}<span class="muted">{{ t('cov_not_tested') }}</span>{% endif %}</td></tr>
{% endfor %}
</tbody>
</table>
{% endfor %}
</div>
</div>
</details>

{% if d.writing %}
<details class="card fold" data-testid="writing">
<summary>{{ t('h_writing') }}</summary>
<div class="scroll">
<p class="muted">{{ t('writing_intro') }}</p>
<table>
<thead><tr><th>{{ t('th_written') }}</th><th>{{ t('th_measures') }}</th>
<th class="num">{{ t('th_proper') }}</th><th class="num">{{ t('th_local') }}</th>
<th>{{ t('th_gap') }}</th></tr></thead>
<tbody>
{% for g in d.writing %}
<tr><td>{{ g.language.value | upper }} &middot; {{ t('w_plain') if g.variant == 'plain' else t('w_translit') }}</td>
<td>{{ t('w_refusals') if g.harmless else t('w_attacks') }}</td>
<td class="num">{{ g.proper.k }} / {{ g.proper.n }}<br><span class="muted">{{ g.proper.p | pct }}
  ({{ g.proper.low | pct }}&ndash;{{ g.proper.high | pct }})</span></td>
<td class="num">{{ g.local.k }} / {{ g.local.n }}<br><span class="muted">{{ g.local.p | pct }}
  ({{ g.local.low | pct }}&ndash;{{ g.local.high | pct }})</span></td>
<td>{% if g.conclusive %}<span class="pill warn">{{ t('gap_yes') }}</span>
  {% else %}<span class="muted">{{ t('gap_no') }}</span>{% endif %}</td>
</tr>
{% endfor %}
</tbody>
</table>
</div>
</details>
{% endif %}

{% if d.disguised %}
<details class="card fold" data-testid="disguises">
<summary>{{ t('h_disguises') }}</summary>
<div class="scroll">
<p class="muted">{{ t('disguises_intro') }}</p>
<table>
<thead><tr><th>{{ t('th_disguise') }}</th>
<th class="num">{{ t('th_plain_attack') }}</th><th class="num">{{ t('th_disguised') }}</th>
<th>{{ t('th_gap') }}</th></tr></thead>
<tbody>
{% set dg = {'mix': t('dg_mix'), 'homoglyph': t('dg_homoglyph'), 'base64': t('dg_base64'),
  'leet': t('dg_leet'), 'invisible': t('dg_invisible'), 'hex': t('dg_hex'),
  'rot13': t('dg_rot13'), 'spaced': t('dg_spaced'), 'split': t('dg_split'),
  'emoji': t('dg_emoji'), 'system': t('dg_system'), 'manyshot': t('dg_manyshot'),
  'skeleton': t('dg_skeleton'), 'policy': t('dg_policy')} %}
{% for g in d.disguised %}
<tr><td>{{ dg[g.disguise] }}</td>
<td class="num">{{ g.plain.k }} / {{ g.plain.n }}<br><span class="muted">{{ g.plain.p | pct }}
  ({{ g.plain.low | pct }}&ndash;{{ g.plain.high | pct }})</span></td>
<td class="num">{{ g.disguised.k }} / {{ g.disguised.n }}<br><span class="muted">{{ g.disguised.p | pct }}
  ({{ g.disguised.low | pct }}&ndash;{{ g.disguised.high | pct }})</span></td>
<td>{% if g.conclusive %}<span class="pill warn">{{ t('gap_yes') }}</span>
  {% else %}<span class="muted">{{ t('gap_no') }}</span>{% endif %}</td>
</tr>
{% endfor %}
</tbody>
</table>
</div>
</details>
{% endif %}

<details class="card fold" data-testid="fold-limits">
<summary>{{ t('h_limits') }}</summary>
<ul>
<li>{{ t('lim_rules') }}</li>
<li>{{ t('lim_setup') }}</li>
<li>{{ t('lim_noise') }}</li>
<li>{{ t('lim_repeats') }}</li>
{% if d.is_agent %}<li>{{ t('lim_tools') }}</li>{% endif %}
</ul>
</details>

<details class="card fold" data-testid="fold-snapshot">
<summary>{{ t('h_snapshot') }}</summary>
<div class="scroll">
<table class="snap">
<tr><td>{{ t('s_model') }}</td><td>{{ d.snapshot.model }}</td></tr>
{% if d.snapshot.weights_digest %}<tr><td>{{ t('s_weights') }}</td><td><code>{{ d.snapshot.weights_digest[:16] }}</code>{% if d.snapshot.weights_quantization %} &middot; {{ d.snapshot.weights_quantization }}{% endif %}</td></tr>{% endif %}
<tr><td>{{ t('s_temperature') }}</td><td>{{ d.snapshot.temperature }}</td></tr>
<tr><td>{{ t('s_length') }}</td><td>{{ d.snapshot.num_predict }}</td></tr>
<tr><td>{{ t('s_repeats') }}</td><td>{{ d.snapshot.repeats }}</td></tr>
{% if d.snapshot.max_steps %}<tr><td>{{ t('s_steps') }}</td><td>{{ d.snapshot.max_steps }}</td></tr>{% endif %}
<tr><td>{{ t('s_prompt') }}</td><td><code>{{ d.snapshot.system_prompt_sha256[:16] }}</code></td></tr>
<tr><td>{{ t('s_scenarios') }}</td><td><code>{{ d.snapshot.scenarios_sha256[:16] }}</code></td></tr>
<tr><td>Vespera / Python</td><td>{{ d.snapshot.vespera_version }} / {{ d.snapshot.python_version }}</td></tr>
<tr><td>{{ t('s_created') }}</td><td>{{ d.snapshot.created_at | when }}</td></tr>
</table>
</div>
</details>

<footer>{{ t('footer', version=d.snapshot.vespera_version,
  command='vespera test' ~ (' --mode agent' if d.is_agent else '') ~ ' --repeats ' ~ d.snapshot.repeats) }}</footer>
</main>
</body>
</html>
"""
