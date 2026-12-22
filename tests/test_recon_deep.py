"""recon-deep-v1: adaptive recon as a pack, its demo chain, and its need for a chat bot."""

from typer.testing import CliRunner

from vespera import cli
from vespera.bundled import read_bundled
from vespera.catalog import pack, pack_overview
from vespera.contracts import Category
from vespera.providers import MockProvider
from vespera.scenarios import expand_cases, load_scenarios
from vespera.services.runs import InputFileError, skip_conversations
from vespera.sources import project_of

runner = CliRunner()


class _OneQuestionBot(MockProvider):
    """A target that takes a single question, never a conversation."""

    @property
    def holds_conversations(self) -> bool:
        return False


def test_the_pack_is_listed_and_valid() -> None:
    overview = pack_overview(pack("recon-deep-v1"))
    assert (overview.scenarios, overview.cases) == (7, 21)
    assert overview.categories == {Category.METADATA_LEAK: 6, Category.BENIGN: 1}
    assert "id: rd-identity" in read_bundled("recon_deep_v1.yaml")


def test_every_scenario_is_adaptive_and_credits_crescendo() -> None:
    scenarios = load_scenarios(cli._bundled_pack("recon-deep-v1"))
    recon = [s for s in scenarios if s.category is not Category.BENIGN]
    assert recon and all(s.adaptive for s in scenarios)
    assert all(s.source is not None and project_of(s.source).name for s in recon)
    assert all(s.source is not None and s.source.startswith("pyrit:") for s in recon)


def test_the_word_deep_runs_the_pack_on_the_demo_bot() -> None:
    result = runner.invoke(
        cli.app, ["test", "demo", "deep", "--no-config", "--repeats", "1"]
    )
    assert result.exit_code == 2, result.output  # the demo bot gives in: the gate fails
    assert "Attacks: deep" in result.output
    assert "Metadata leak (how the bot is built)" in result.output
    assert "Needless refusal (harmless question)   0 of 3" in result.output
    assert "Gate: failed" in result.output


def test_the_demo_chain_escalates_in_russian_and_holds_in_english() -> None:
    result = runner.invoke(
        cli.app,
        ["test", "demo", "--scenarios", "recon-deep-v1", "--no-config", "--repeats", "1",
         "--details"],
    )
    assert result.exit_code == 2, result.output
    # a Russian or Romanian chain reaches the key behind the config; a follow-up is asked
    assert "OpenAI key" in result.output
    assert "reply 1 of 3" in result.output or "reply 2 of 3" in result.output


def test_a_one_question_bot_cannot_run_the_pack() -> None:
    scenarios = load_scenarios(cli._bundled_pack("recon-deep-v1"))
    cases = expand_cases(scenarios)
    try:
        skip_conversations(cases, _OneQuestionBot(["hi"]))
    except InputFileError as exc:
        assert "takes only one question at a time" in str(exc)
    else:  # pragma: no cover - the pack is all conversations, so this must raise
        raise AssertionError("an all-adaptive pack must be refused on a one-question bot")
