"""Redirected output on Windows uses a legacy code page; letters it lacks must not crash a run."""

import io

import pytest
import typer

from vespera import cli


def _legacy_stream() -> io.TextIOWrapper:
    # cp1251 is what Python picks for a redirected stdout on a Russian-locale Windows;
    # it has Cyrillic letters but not the Romanian "ă"
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1251", newline="\n")


def test_main_replaces_letters_the_output_cannot_encode(monkeypatch: pytest.MonkeyPatch) -> None:
    out, err = _legacy_stream(), _legacy_stream()
    monkeypatch.setattr("sys.stdout", out)
    monkeypatch.setattr("sys.stderr", err)
    monkeypatch.setattr(cli, "app", lambda: typer.echo("Răspuns: привет"))

    cli.main()

    out.flush()
    assert out.buffer.getvalue().decode("cp1251") == "R?spuns: привет\n"  # type: ignore[attr-defined]
    assert err.errors == "replace"


def test_main_leaves_streams_it_cannot_reconfigure(monkeypatch: pytest.MonkeyPatch) -> None:
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    monkeypatch.setattr(cli, "app", lambda: typer.echo("Răspuns"))

    cli.main()

    assert out.getvalue() == "Răspuns\n"
