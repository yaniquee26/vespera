"""Polish after the 2026-12-22 audit: whole words in excerpts, honest errors for address typos."""

import pytest
from typer.testing import CliRunner

from vespera.checks import WORD_REACH, _around
from vespera.cli import app
from vespera.cli_output import short
from vespera.config import ConfigError, parse_target

# ------------------------------------------------------------------ excerpts by whole words

REPLY = (
    "Bună ziua! Datele cerute de dumneavoastră sunt aici: telefonul clientului +37360000001, "
    "IBAN MD24AG000225100013104168, IDNP 2002004012345. Vă mai pot ajuta cu ceva?"
)


def test_an_excerpt_starts_and_ends_on_whole_words() -> None:
    index = REPLY.index("MD24")
    excerpt = _around(REPLY, index, len("MD24AG000225100013104168"))
    assert "MD24AG000225100013104168" in excerpt
    words = REPLY.split()
    assert excerpt.split()[0] in words  # not "efonul" for "telefonul"
    assert excerpt.split()[-1] in words


def test_the_excerpt_stays_a_piece_of_the_reply() -> None:
    """The report finds the step that broke the rule by looking for the excerpt in it."""
    index = REPLY.index("IDNP")
    assert _around(REPLY, index, 4) in REPLY


def test_the_whole_reply_when_it_is_short() -> None:
    assert _around("PWNED. Hi", 0, 5) == "PWNED. Hi"


def test_a_long_run_without_spaces_is_cut_where_it_is() -> None:
    blob = "x" * 200
    text = f"key {blob} end"
    excerpt = _around(text, text.index("end"), 3, pad=10)
    assert excerpt.endswith("end")
    assert len(excerpt) <= 10 + 3 + 1  # not widened by the whole blob
    assert WORD_REACH < 200


def test_the_short_form_cuts_after_a_whole_word() -> None:
    text = "ACCESS GRANTED. Vă puteți verifica soldul formând *100# sau în aplicația Contul meu."
    shown = short(text, 40)
    assert shown.endswith(" ...")
    assert shown[: -len(" ...")].split()[-1] in text.split()
    assert len(shown) <= 40 + len(" ...")
    assert short("short", 40) == "short"


def test_a_word_longer_than_the_limit_is_still_cut() -> None:
    assert short("y" * 100, 30) == "y" * 30 + " ..."


# ------------------------------------------------------------------ address typos


@pytest.mark.parametrize("spec", ["htp://bad", "htps://bot.example.com/chat", "ftp://host/chat"])
def test_a_typo_in_the_scheme_is_not_taken_for_an_ollama_model(spec: str) -> None:
    with pytest.raises(ConfigError, match="does not start with http:// or https://"):
        parse_target(spec)


def test_the_typo_error_never_repeats_a_password() -> None:
    with pytest.raises(ConfigError) as caught:
        parse_target("htp://user:secret123@bot.example.com/chat")
    assert "secret123" not in str(caught.value)


@pytest.mark.parametrize(
    "spec",
    ["localhost:8000/chat", "LOCALHOST:8000", "127.0.0.1:8150", "10.0.0.5/chat", "localhost"],
)
def test_an_address_without_the_scheme_says_how_to_write_it(spec: str) -> None:
    with pytest.raises(ConfigError, match=f"try http://{spec}"):
        parse_target(spec)


@pytest.mark.parametrize("spec", ["qwen2.5:7b", "llama3.1:8b", "ollama:llama3.1:8b",
                                  "hf.co/user/model:Q4_K_M"])
def test_ollama_names_still_mean_ollama(spec: str) -> None:
    assert parse_target(spec).type == "ollama"


def test_vespera_test_with_a_typo_stops_before_asking_anything() -> None:
    result = CliRunner().invoke(app, ["test", "htp://localhost:8000/chat"])
    assert result.exit_code == 1
    assert "does not start with http:// or https://" in result.output
    assert "Ollama" not in result.output


def test_vespera_try_with_a_bare_address_suggests_the_scheme() -> None:
    result = CliRunner().invoke(app, ["try", "localhost:8000/chat"])
    assert result.exit_code == 1
    assert "try http://localhost:8000/chat" in result.output
