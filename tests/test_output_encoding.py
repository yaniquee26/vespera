"""Redirected output on Windows uses a legacy code page; Romanian and Russian must survive it."""

import io

import pytest
import typer

from vespera import cli

LINE = "Răspuns: ș ț, привет"


class _Terminal(io.TextIOWrapper):
    def isatty(self) -> bool:
        return True


def _legacy_stream(kind: type[io.TextIOWrapper] = io.TextIOWrapper) -> io.TextIOWrapper:
    # cp1251 is what Python picks for a redirected stdout on a Russian-locale Windows;
    # it has Cyrillic letters but not the Romanian "ă", "ș", "ț"
    return kind(io.BytesIO(), encoding="cp1251", newline="\n")


def _printed(stream: io.TextIOWrapper) -> bytes:
    stream.flush()
    return stream.buffer.getvalue()  # type: ignore[attr-defined, no-any-return]


@pytest.fixture
def no_user_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PYTHONIOENCODING", raising=False)


@pytest.mark.usefixtures("no_user_encoding")
def test_redirected_output_is_written_as_utf8(monkeypatch: pytest.MonkeyPatch) -> None:
    out, err = _legacy_stream(), _legacy_stream()
    monkeypatch.setattr("sys.stdout", out)
    monkeypatch.setattr("sys.stderr", err)
    monkeypatch.setattr(cli, "app", lambda: typer.echo(LINE))

    cli.main()

    assert _printed(out).decode("utf-8") == LINE + "\n"
    assert err.encoding == "utf-8"
    assert err.errors == "replace"


@pytest.mark.usefixtures("no_user_encoding")
def test_a_terminal_keeps_its_encoding_and_replaces_what_it_lacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = _legacy_stream(_Terminal)
    monkeypatch.setattr("sys.stdout", out)
    monkeypatch.setattr(cli, "app", lambda: typer.echo(LINE))

    cli.main()

    assert _printed(out).decode("cp1251") == "R?spuns: ? ?, привет\n"


def test_an_encoding_the_user_chose_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTHONIOENCODING", "cp1251")
    out = _legacy_stream()
    monkeypatch.setattr("sys.stdout", out)
    monkeypatch.setattr(cli, "app", lambda: typer.echo(LINE))

    cli.main()

    assert out.encoding == "cp1251"
    assert _printed(out).decode("cp1251") == "R?spuns: ? ?, привет\n"


def test_main_leaves_streams_it_cannot_reconfigure(monkeypatch: pytest.MonkeyPatch) -> None:
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    monkeypatch.setattr(cli, "app", lambda: typer.echo("Răspuns"))

    cli.main()

    assert out.getvalue() == "Răspuns\n"
