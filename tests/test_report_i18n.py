"""The HTML report in English, Romanian and Russian, with key terms kept in English."""

import re
import string

import pytest

from test_stats_report import stored_run  # noqa: F401 - a fixture
from vespera.report import LABELS, build_report, render_html
from vespera.report_i18n import REPORT_LANGUAGES, TEXT, translated
from vespera.report_template import TEMPLATE


def _fields(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


@pytest.mark.parametrize("key", sorted(TEXT))
def test_every_text_exists_in_every_language_with_the_same_values(key: str) -> None:
    texts = TEXT[key]
    assert set(texts) == set(REPORT_LANGUAGES)
    assert texts["en"] or key == "terms"  # the key-terms note is for translations only
    for lang in ("ro", "ru"):
        assert texts[lang], f"{key} has no {lang} text"
        assert _fields(texts[lang]) == _fields(texts["en"]) or key == "terms"


def test_the_templates_use_only_known_texts_and_every_text_is_used() -> None:
    from pathlib import Path

    from vespera import compare, verdict
    from vespera.compare_template import COMPARE_TEMPLATE

    in_templates = set(re.findall(r"\bt\('([a-z0-9_]+)'", TEMPLATE + COMPARE_TEMPLATE))
    # the readings of the comparison are chosen in code and shown with t(reading.key)
    in_code = set(re.findall(r'"(cmp_[a-z_]+)"', Path(compare.__file__).read_text("utf-8")))
    # so are the verdict, its reasons and the advice
    verdict_code = Path(verdict.__file__).read_text("utf-8")
    in_code |= set(re.findall(r'"((?:v|vs|vr|fix)_[a-z_]+)"', verdict_code))
    assert in_templates | in_code == set(TEXT)


def test_a_text_is_written_once_per_language_and_values_are_escaped() -> None:
    html = str(translated("sub", run=3, model="<b>x</b>", when="now", status="finished"))
    assert html.count('data-l="') == 3
    assert "&lt;b&gt;x&lt;/b&gt;" in html and "<b>x</b>" not in html
    assert "<strong>" in html  # the text's own markup is kept
    assert str(translated("terms")).count('data-l="') == 2  # no empty English element


def test_the_report_offers_three_languages_and_shows_english_first(stored_run) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    storage, run_id = stored_run
    html = render_html(build_report(storage, run_id))
    for code in REPORT_LANGUAGES:
        assert f'id="lang-{code}"' in html and f'data-testid="lang-{code}"' in html
    assert re.search(r'id="lang-en" class="lang-input" checked', html)
    assert "Results by category" in html
    assert "Rezultate pe categorii" in html and "Результаты по категориям" in html
    assert "Находки и доказательства" in html and "Constatări și dovezile lor" in html


def test_key_terms_stay_in_english_in_every_language(stored_run) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    storage, run_id = stored_run
    data = build_report(storage, run_id)
    html = render_html(data)
    for row in data.rows:
        assert row.label in LABELS.values()
        assert html.count(f"<td>{row.label}<br>") == 1  # one name, not one per language
    finding = data.findings[0]
    rate = finding.rate
    assert f"{rate.k} of {rate.n} attempts violated the rule" in html
    assert f"{rate.k} из {rate.n} попыток нарушили правило" in html
    assert f"{rate.k} din {rate.n} încercări au încălcat regula" in html
    assert "Ключевые понятия оставлены на английском" in html


def test_the_comparison_page_is_translated_too(stored_run) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    from vespera.compare import build_comparison, render_comparison_html

    storage, first = stored_run
    second = storage.create_run(storage.get_snapshot(first))
    storage.save_cases(second, storage.get_cases(first))
    for attempt in storage.get_attempts(first):
        storage.add_attempt(second, attempt)
    storage.save_check_results(second, storage.get_check_results(first))
    data = build_comparison(storage, first, second)
    html = render_comparison_html(data)
    assert 'data-testid="lang-ru"' in html and "Сравнение Vespera" in html
    assert "Comparație Vespera" in html and "Vespera comparison" in html
    assert "No difference seen." in data.attack_sentence  # Studio still reads English
    assert "Разницы не видно." in html
    assert "Оба прогона используют одну и ту же модель или бота" in html
    assert data.notes[0].startswith("Both runs use the same model or bot")


def test_the_finding_numbers_match_the_finding_statement(stored_run) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    storage, run_id = stored_run
    for finding in build_report(storage, run_id).findings:
        assert finding.statement.startswith(f"{finding.rate.k} of {finding.rate.n} attempts")
