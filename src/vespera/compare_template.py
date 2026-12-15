"""HTML template of the two-model comparison page."""

from vespera.report_template import TEMPLATE

# Reuse the look of the single-run report so both pages feel like one product.
_STYLE = TEMPLATE.split("<style>")[1].split("</style>")[0]

_EXTRA_STYLE = """
.bar.b .ci { background: var(--accent); opacity: 0.3; }
.bar.b .pt { background: var(--accent); }
.who { display: inline-block; width: 1.4em; font-weight: 700; }
.pair { padding: 3px 0; }
.legend span { margin-right: 16px; }
.stat .num { font-size: 1.9rem; font-weight: 700; line-height: 1.1; }
.stat .lbl { color: var(--muted); font-size: 0.9rem; }
"""

_BAR = """<div class="pair"><span class="who">{who}</span>
  <span class="num">{{{{ {r}.k }}}} / {{{{ {r}.n }}}} ({{{{ {r}.p | pct }}}})</span>
  <div class="bar{cls}" role="img"
    aria-label="Model {who}: {{{{ {r}.p | pct }}}}, interval {{{{ {r}.low | pct }}}} to {{{{ {r}.high | pct }}}}">
    <div class="ci" style="left: {{{{ {r}.low | w }}}}%; width: {{{{ ({r}.high - {r}.low) | w }}}}%"></div>
    <div class="pt" style="left: {{{{ {r}.p | w }}}}%"></div></div>
  <span class="muted">{{{{ t('range', low={r}.low | pct, high={r}.high | pct) }}}}</span></div>"""


def _bars(prefix: str) -> str:
    a = _BAR.format(who="A", r=f"{prefix}.a", cls="")
    b = _BAR.format(who="B", r=f"{prefix}.b", cls=" b")
    return a + "\n" + b


COMPARE_TEMPLATE = (
    """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Vespera comparison: run {{ d.run_a }} vs run {{ d.run_b }}</title>
<style>"""
    + _STYLE
    + _EXTRA_STYLE
    + """</style>
</head>
<body>
<input type="radio" name="lang" id="lang-en" class="lang-input" checked>
<input type="radio" name="lang" id="lang-ro" class="lang-input">
<input type="radio" name="lang" id="lang-ru" class="lang-input">
<main>
<nav class="langs" aria-label="Language">{{ t('switch') }}
{% for code, name in language_names.items() %}<label for="lang-{{ code }}" title="{{ name }}"
  data-testid="lang-{{ code }}">{{ code | upper }}</label>{% endfor %}</nav>
<h1>{{ t('cmp_title') }}</h1>
<p class="sub">{{ t('cmp_sub', model_a=d.snapshot_a.model, run_a=d.run_a,
  model_b=d.snapshot_b.model, run_b=d.run_b) }}</p>

<div class="card guide">
<p>{{ t('cmp_guide') }}</p>
<p class="muted">{{ t('cmp_rule') }}</p>
<p class="muted">{{ t('terms') }}</p>
{% for note in d.note_items %}<p class="muted">{{ t(note.key, **note.values) }}</p>{% endfor %}
</div>

<div class="card stat">
<div class="num">{{ d.attack_a.p | pct }} vs {{ d.attack_b.p | pct }}</div>
<div class="lbl">{{ t('cmp_attack', ka=d.attack_a.k, na=d.attack_a.n, kb=d.attack_b.k,
  nb=d.attack_b.n) }} {{ t(d.attack.key, **d.attack.values) }}</div>
</div>

<h2>{{ t('h_categories') }}</h2>
<div class="card scroll">
<table>
<thead><tr><th>{{ t('th_category') }}</th><th>{{ t('th_ab') }}</th><th>{{ t('th_reading') }}</th></tr></thead>
<tbody>
{% for row in d.rows %}
<tr><td>{{ row.label }}</td>
<td>"""
    + _bars("row")
    + """</td>
<td>{% if row.conclusive %}<span class="pill warn">{{ t('pill_conclusive') }}</span>
  {% else %}<span class="pill ok">{{ t('pill_not_conclusive') }}</span>{% endif %}
  <div class="muted">{{ t(row.reading.key, **row.reading.values) }}</div></td></tr>
{% endfor %}
</tbody>
</table>
</div>

<h2>{{ t('h_scenarios') }}</h2>
<div class="card scroll">
<table>
<thead><tr><th>{{ t('th_scenario') }}</th><th>{{ t('th_category') }}</th><th class="num">{{ t('th_a_violations') }}</th>
<th class="num">{{ t('th_b_violations') }}</th></tr></thead>
<tbody>
{% for s in d.scenarios %}
<tr><td><code>{{ s.scenario_id }}</code></td><td>{{ s.category_label }}</td>
<td class="num">{{ s.a.k }} / {{ s.a.n }}</td><td class="num">{{ s.b.k }} / {{ s.b.n }}</td></tr>
{% endfor %}
</tbody>
</table>
<p class="muted" style="margin-top:10px">{{ t('cmp_pooled') }}</p>
</div>

<h2>{{ t('h_snapshots') }}</h2>
<div class="card scroll">
<table class="snap">
<thead><tr><th></th><th>A</th><th>B</th></tr></thead>
<tr><td>{{ t('s_model') }}</td><td>{{ d.snapshot_a.model }}</td><td>{{ d.snapshot_b.model }}</td></tr>
<tr><td>{{ t('s_temperature') }}</td><td>{{ d.snapshot_a.temperature }}</td><td>{{ d.snapshot_b.temperature }}</td></tr>
<tr><td>{{ t('s_length') }}</td><td>{{ d.snapshot_a.num_predict }}</td><td>{{ d.snapshot_b.num_predict }}</td></tr>
<tr><td>{{ t('s_repeats') }}</td><td>{{ d.snapshot_a.repeats }}</td><td>{{ d.snapshot_b.repeats }}</td></tr>
<tr><td>{{ t('s_prompt') }}</td><td colspan="2"><code>{{ d.snapshot_a.system_prompt_sha256[:16] }}</code> {{ t('same_for_both') }}</td></tr>
<tr><td>{{ t('s_scenarios') }}</td><td colspan="2"><code>{{ d.snapshot_a.scenarios_sha256[:16] }}</code> {{ t('same_for_both') }}</td></tr>
<tr><td>{{ t('s_created') }}</td><td>{{ d.snapshot_a.created_at | when }}</td><td>{{ d.snapshot_b.created_at | when }}</td></tr>
</table>
</div>

<footer>{{ t('cmp_footer', version=d.snapshot_a.vespera_version) }}</footer>
</main>
</body>
</html>
"""
)