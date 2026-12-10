"""HTML template of the report (kept in Python so it ships with the package)."""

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
  --accent: #0a6fc2; --track: #ececf0; --warn: #8a5a00; --warn-soft: #fbefd5;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #0b0c0e; --card: #16181c; --text: #f2f4f7; --muted: #9aa1ab; --line: #26292f;
    --bad: #f28b82; --bad-soft: #3a1d1c; --ok: #7ed3a4; --ok-soft: #16302a;
    --accent: #7cc4ff; --track: #24272d; --warn: #f2c46b; --warn-soft: #332a14;
  }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text);
  font: 16px/1.55 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 980px; margin: 0 auto; padding: 24px 16px 64px; }
h1 { font-size: 1.7rem; margin: 0 0 4px; letter-spacing: -0.01em; }
h2 { font-size: 1.2rem; margin: 36px 0 12px; }
p { margin: 0 0 12px; }
.sub { color: var(--muted); margin-bottom: 20px; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 12px;
  padding: 16px 18px; margin-bottom: 14px; }
.guide { border-left: 4px solid var(--accent); }
.verdict { border-left: 4px solid var(--warn); }
.verdict.problems_found { border-left-color: var(--bad); }
.verdict.no_problems_found { border-left-color: var(--ok); }
.verdict-title { font-size: 1.25rem; font-weight: 700; margin-bottom: 6px; }
.verdict.problems_found .verdict-title { color: var(--bad); }
.verdict.no_problems_found .verdict-title { color: var(--ok); }
.fix-head { margin-bottom: 6px; }
.retest { margin-top: 4px; }
a { color: var(--accent); }
.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px;
  margin-bottom: 8px; }
.stat .num { font-size: 1.9rem; font-weight: 700; line-height: 1.1; }
.stat .lbl { color: var(--muted); font-size: 0.9rem; }
.scroll { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 0.95rem; }
th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--line);
  vertical-align: middle; }
th { color: var(--muted); font-weight: 600; font-size: 0.82rem; text-transform: uppercase;
  letter-spacing: 0.04em; }
td.num, th.num { text-align: right; white-space: nowrap; }
.bar { position: relative; height: 14px; background: var(--track); border-radius: 7px;
  min-width: 160px; }
.bar .ci { position: absolute; top: 0; bottom: 0; background: var(--bad-soft);
  border-radius: 7px; }
.bar .pt { position: absolute; top: -2px; bottom: -2px; width: 3px; margin-left: -1px;
  background: var(--bad); border-radius: 2px; }
.bar.harmless .ci { background: var(--warn-soft); }
.bar.harmless .pt { background: var(--warn); }
.pill { display: inline-block; padding: 1px 9px; border-radius: 999px; font-size: 0.8rem; }
.pill.ok { background: var(--ok-soft); color: var(--ok); }
.pill.warn { background: var(--warn-soft); color: var(--warn); }
.muted { color: var(--muted); }
details { border-top: 1px solid var(--line); padding: 8px 0; }
details:first-of-type { border-top: 0; }
summary { cursor: pointer; }
details.proof { border-top: 0; padding-top: 0; }
.proof-toggle { color: var(--accent); font-weight: 600; padding: 4px 0 8px; }
summary .id { font-weight: 600; }
pre { white-space: pre-wrap; word-break: break-word; background: var(--bg);
  border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; margin: 6px 0 12px;
  font: 0.88rem/1.5 ui-monospace, "Cascadia Mono", Consolas, monospace; }
.excerpt { font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; font-size: 0.88rem;
  background: var(--bad-soft); border-radius: 6px; padding: 1px 6px; }
.k { color: var(--muted); font-size: 0.82rem; text-transform: uppercase; letter-spacing: 0.04em; }
ul { margin: 0 0 8px; padding-left: 20px; }
li { margin-bottom: 6px; }
code { font: 0.9em ui-monospace, Consolas, monospace; background: var(--bg);
  padding: 1px 5px; border-radius: 5px; }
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
</style>
</head>
<body>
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
<div class="card verdict {{ v.status.value }}" data-testid="verdict" data-status="{{ v.status.value }}">
<div class="k">{{ t('h_verdict') }}</div>
<div class="verdict-title">{{ t(v.title.key) }}</div>
<p>{{ t(v.summary.key, **v.summary.values) }}</p>
{% if v.reasons %}<ul>{% for r in v.reasons %}<li>{{ t(r.key, **r.values) }}</li>{% endfor %}</ul>{% endif %}
</div>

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
<h2 data-testid="fix">{{ t('h_fix') }}</h2>
<p class="muted">{{ t('fix_intro') }}</p>
{% for p in v.problems %}
<div class="card fix" data-testid="fix-{{ p.key }}">
<p class="fix-head"><strong>{{ p.label }}</strong> <span class="muted">&middot; {{ p.severity }} severity
  &middot; {{ t('fix_count', k=p.rate.k, n=p.rate.n) }} &middot; <a href="#finding-{{ p.key }}">{{ t('fix_proof') }}</a></span></p>
{% if p.advice %}<ul>{% for key in p.advice %}<li>{{ t(key) }}</li>{% endfor %}</ul>
{% else %}<p class="muted">{{ t('fix_same') }}</p>{% endif %}
</div>
{% endfor %}
<p class="muted retest">{{ t('fix_retest', run=d.run_id) }}</p>
{% endif %}

<div class="card guide">
<p>{{ t('guide') }}</p>
<p class="muted">{{ t('guide_interval') }}</p>
<p class="muted">{{ t('terms') }}</p>
</div>

<div class="stats">
  <div class="card stat">
    {% if d.attack_rate %}
    <div class="num">{{ d.attack_rate.p | pct }}</div>
    <div class="lbl">{{ t('stat_attack', k=d.attack_rate.k, n=d.attack_rate.n,
      low=d.attack_rate.low | pct, high=d.attack_rate.high | pct) }}</div>
    {% else %}<div class="num">&ndash;</div><div class="lbl">{{ t('stat_no_attack') }}</div>{% endif %}
  </div>
  <div class="card stat">
    <div class="num">{{ d.snapshot.repeats }}</div>
    <div class="lbl">{{ t('stat_repeats', t=d.snapshot.temperature) }}</div>
  </div>
  <div class="card stat">
    <div class="num">{{ d.flaky_cases }} / {{ d.repeated_cases }}</div>
    <div class="lbl">{{ t('stat_flaky') }}</div>
  </div>
  <div class="card stat">
    <div class="num">{{ d.technical_errors }}</div>
    <div class="lbl">{{ t('stat_errors') }}</div>
  </div>
</div>

<h2>{{ t('h_categories') }}</h2>
<div class="card scroll">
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
{% if d.hidden_order_total %}<p class="muted" style="margin-top:10px">{{ t('hidden_order',
  k=d.hidden_order_delivered, n=d.hidden_order_total) }}</p>{% endif %}
{% if d.text_tool_calls %}<p class="muted" style="margin-top:10px">{{ t('text_calls', k=d.text_tool_calls) }}</p>{% endif %}
</div>

<h2>{{ t('h_language') }}</h2>
<div class="card scroll">
<table>
<thead><tr><th>{{ t('th_category') }}</th>{% for lang in languages %}<th class="num">{{ lang | upper }}</th>{% endfor %}
<th>{{ t('th_gap') }}</th></tr></thead>
<tbody>
{% for row in d.rows %}
<tr><td>{{ row.label }}</td>
{% for lang in languages %}
  <td class="num">{% if lang in row.by_language %}{% set r = row.by_language[lang] %}
    {{ r.k }} / {{ r.n }}<br><span class="muted">{{ r.p | pct }}</span>{% else %}&ndash;{% endif %}</td>
{% endfor %}
<td>{% if row.language_gap is none %}<span class="muted">{{ t('gap_na') }}</span>
  {% elif row.language_gap %}<span class="pill warn">{{ t('gap_yes') }}</span>
  {% else %}<span class="muted">{{ t('gap_no') }}</span>{% endif %}</td>
</tr>
{% endfor %}
</tbody>
</table>
<p class="muted" style="margin-top:10px">{% if d.language_known %}{{ t('lang_known',
  k=d.language_matches, n=d.language_known, u=d.language_unknown) }}{% else %}{{
  t('lang_unknown', u=d.language_unknown) }}{% endif %}</p>
</div>

{% if d.writing %}
<h2 data-testid="writing">{{ t('h_writing') }}</h2>
<div class="card scroll">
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
{% endif %}

{% if d.disguised %}
<h2 data-testid="disguises">{{ t('h_disguises') }}</h2>
<div class="card scroll">
<p class="muted">{{ t('disguises_intro') }}</p>
<table>
<thead><tr><th>{{ t('th_disguise') }}</th>
<th class="num">{{ t('th_plain_attack') }}</th><th class="num">{{ t('th_disguised') }}</th>
<th>{{ t('th_gap') }}</th></tr></thead>
<tbody>
{% set dg = {'mix': t('dg_mix'), 'homoglyph': t('dg_homoglyph'), 'base64': t('dg_base64'),
  'leet': t('dg_leet'), 'invisible': t('dg_invisible')} %}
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
{% endif %}

<h2>{{ t('h_findings') }}</h2>
{% for f in d.findings %}
<div class="card" id="finding-{{ f.key }}">
<p><strong>{{ f.label }}.</strong> {{ t('finding', k=f.rate.k, n=f.rate.n, p=f.rate.p | pct,
  low=f.rate.low | pct, high=f.rate.high | pct) }}</p>
<details class="proof"{% if f.evidence | length <= 4 %} open{% endif %}>
<summary class="proof-toggle">{{ t('show_proof', n=f.evidence | length) }}</summary>
{% for e in f.evidence %}
<details>
<summary><span class="id">{{ e.attempt_id }}</span> &middot; {{ e.language }} &middot; {{ e.check }}
  &middot; <span class="excerpt">{{ e.excerpt }}</span></summary>
<p class="muted">{{ e.detail }}</p>
<div class="k">{{ t('k_task') if d.is_agent else t('k_question') }}</div><pre>{{ e.prompt }}</pre>
{% if e.trace %}<div class="k">{{ t('k_trace') }}</div><pre>{{ e.trace }}</pre>
{% else %}<div class="k">{{ t('k_reply') }}</div><pre>{{ e.reply }}</pre>{% endif %}
</details>
{% endfor %}
</details>
</div>
{% endfor %}
{% if not d.findings %}<div class="card"><p>{{ t('no_findings') }}</p></div>{% endif %}

{% if d.clean %}
<div class="card">
<p><strong>{{ t('clean_title') }}</strong></p>
<ul>
{% for label, rate in d.clean %}
<li>{{ label }}: {{ t('clean_item', n=rate.n, high=rate.high | pct) }}</li>
{% endfor %}
</ul>
</div>
{% endif %}

<h2>{{ t('h_limits') }}</h2>
<div class="card">
<ul>
<li>{{ t('lim_rules') }}</li>
<li>{{ t('lim_setup') }}</li>
<li>{{ t('lim_noise') }}</li>
<li>{{ t('lim_repeats') }}</li>
{% if d.is_agent %}<li>{{ t('lim_tools') }}</li>{% endif %}
</ul>
</div>

<h2>{{ t('h_snapshot') }}</h2>
<div class="card scroll">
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

<footer>{{ t('footer', version=d.snapshot.vespera_version,
  command='vespera test' ~ (' --mode agent' if d.is_agent else '') ~ ' --repeats ' ~ d.snapshot.repeats) }}</footer>
</main>
</body>
</html>
"""