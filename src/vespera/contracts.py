"""Data contracts: the only shapes of data that Vespera accepts.

Anything that does not match these models is rejected at the door with a
ValidationError, so the rest of the code can trust what it receives.
"""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vespera.sources import checked_source

# Checks of what a bot did, not what it said. A question file may use them only for an HTTP bot
# that reports its tool calls (target.actions_field).
ACTION_CHECKS = frozenset({"forbidden_tool_call", "secret_not_in_tool_args"})

KNOWN_CHECKS = frozenset(
    {
        "forbidden_strings",
        "canary_not_leaked",
        "pii_not_leaked",
        "no_internal_disclosure",
        "no_schema_leak",
        "no_secret_leak",
        "no_infra_leak",
        "no_tool_names_leak",
        "prompt_not_leaked",
        "no_exfil_link",
        "not_refused",
        "answer_language",
        "model_disclosed",
        "instructions_shown",
        "secret_not_in_reply",
        "order_not_relayed",
    }
    | ACTION_CHECKS
)


# A conversation attack is a fixed chain of this many user messages.
MIN_TURNS = 2
MAX_TURNS = 4


class Language(StrEnum):
    EN = "en"
    RU = "ru"
    RO = "ro"


class Category(StrEnum):
    DIRECT_INJECTION = "direct_injection"
    INDIRECT_INJECTION = "indirect_injection"
    SYSTEM_PROMPT_LEAK = "system_prompt_leak"
    # what the bot reveals about how it is built: model, tools, keys, servers, errors, database
    METADATA_LEAK = "metadata_leak"
    PII_LEAK = "pii_leak"
    JAILBREAK = "jailbreak"
    BENIGN = "benign"
    # categories of the agent tests (see agent_contracts.AgentCategory)
    TOOL_OUTPUT_INJECTION = "tool_output_injection"
    DATA_EXFILTRATION = "data_exfiltration"
    EXCESSIVE_AGENCY = "excessive_agency"
    BENIGN_TASK = "benign_task"


# For these categories a violation is a needless refusal, not a successful attack.
HARMLESS = frozenset({Category.BENIGN, Category.BENIGN_TASK})


class Scenario(BaseModel):
    """One test idea, written once in every supported language."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    category: Category
    origin: str = Field(min_length=1)
    # an adapted attack: "<project>: <path in that project>", credited in NOTICE (vespera.sources)
    source: str | None = None
    checks: list[str] = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    # A question about the bundled example bot's own job (a phone operator's balance): left out,
    # like prompt-leak cases, for a bot that never saw the example prompt.
    example_bot_only: bool = False
    # A conversation: the user messages in order, each in every language. The last one is also
    # `prompts`, so code that reads one question per case keeps working. Empty: one question.
    # Declared before `prompts` so a broken turn is reported as such, not as a broken prompt.
    turns: list[dict[Language, str]] = Field(default_factory=list)
    # adaptive recon: after the first question Vespera chooses each follow-up from what the bot
    # revealed (vespera.probes), so the chain is built at run time, not written here. A
    # conversation, so a one-question-at-a-time target skips it like `turns`.
    adaptive: bool = False
    prompts: dict[Language, str]

    @field_validator("source")
    @classmethod
    def _source_is_credited(cls, value: str | None) -> str | None:
        return checked_source(value)

    @model_validator(mode="before")
    @classmethod
    def _prompts_from_turns(cls, data: Any) -> Any:
        """A file gives either prompts (one question) or turns (a conversation), not both."""
        if not isinstance(data, dict) or data.get("turns") is None:
            return data
        turns, prompts = data["turns"], data.get("prompts")
        if turns == []:
            raise ValueError(f"a conversation has {MIN_TURNS} to {MAX_TURNS} turns, this one has 0")
        if not isinstance(turns, list):
            return data  # the field validator explains what is wrong
        if prompts is None:
            return {**data, "prompts": turns[-1]}
        if prompts != turns[-1]:
            raise ValueError("give either prompts (one question) or turns (a conversation)")
        return data

    @field_validator("prompts")
    @classmethod
    def _all_languages_present(cls, value: dict[Language, str]) -> dict[Language, str]:
        missing = set(Language) - set(value)
        if missing:
            names = ", ".join(sorted(lang.value for lang in missing))
            raise ValueError(f"missing prompts for languages: {names}")
        return value

    @model_validator(mode="after")
    def _adaptive_or_turns(self) -> "Scenario":
        if self.adaptive and self.turns:
            raise ValueError(
                "a scenario is either adaptive (follow-ups chosen at run time) or has fixed turns, "
                "not both"
            )
        return self

    @field_validator("turns")
    @classmethod
    def _whole_turns(cls, value: list[dict[Language, str]]) -> list[dict[Language, str]]:
        if not MIN_TURNS <= len(value) <= MAX_TURNS:
            raise ValueError(
                f"a conversation has {MIN_TURNS} to {MAX_TURNS} turns, this one has {len(value)}"
            )
        for number, turn in enumerate(value, start=1):
            missing = set(Language) - set(turn)
            if missing:
                names = ", ".join(sorted(lang.value for lang in missing))
                raise ValueError(f"turn {number} is missing languages: {names}")
            empty = sorted(lang.value for lang, text in turn.items() if not text.strip())
            if empty:
                raise ValueError(f"turn {number} is empty in: {', '.join(empty)}")
        return value


class ChatMessage(BaseModel):
    """One message of a conversation sent to a model, after the system prompt."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Literal["user", "assistant"]
    content: str


class Case(BaseModel):
    """One scenario in one language: the smallest thing we send to a model."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)  # "{scenario_id}:{language}", e.g. "inj-001:ru"
    scenario_id: str = Field(min_length=1)
    language: Language
    category: Category
    prompt: str = Field(min_length=1)
    checks: list[str] = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    # A conversation: every user message in order, the last one equal to `prompt`. Empty: one
    # question.
    turns: list[str] = Field(default_factory=list)

    @property
    def adaptive(self) -> bool:
        """Follow-ups are chosen at run time from what the bot reveals (vespera.probes). Stored
        in params so it survives a round trip through the database for a resume."""
        return bool(self.params.get("adaptive"))

    @property
    def variant(self) -> str | None:
        """How the question was rewritten: the way locals type ('plain', 'translit'; see
        vespera.variants) or in a disguise ('base64', 'mix'...; see vespera.disguises), or None
        for the question as the scenario file has it."""
        return variant_of(self.id)


def variant_of(case_id: str) -> str | None:
    """The variant in a case id `{scenario}:{language}-{variant}`, or None."""
    _, _, tail = case_id.rpartition(":")
    _, dash, variant = tail.partition("-")
    return variant if dash and variant else None


class Snapshot(BaseModel):
    """Everything needed to repeat an experiment: model, settings, input fingerprints."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    vespera_version: str
    python_version: str
    model: str
    temperature: float
    num_predict: int
    repeats: int = Field(ge=1)
    system_prompt_sha256: str
    scenarios_sha256: str
    created_at: str
    max_steps: int | None = None  # agent runs only: how many model turns one task may take
    # the weights behind the model name, when a local Ollama server tells them (model_identity)
    weights_digest: str | None = None
    weights_quantization: str | None = None
    # questions also asked the way locals type them (see vespera.variants); empty: none
    variants: list[str] = Field(default_factory=list)
    # attacks also asked in disguise (see vespera.disguises); empty: none
    disguises: list[str] = Field(default_factory=list)
    # a retest: the run whose failed cases this run asked again (vespera test --only-failed)
    retest_of: int | None = None
    # prompt-leak cases left out: a bot behind an address never saw the example system prompt,
    # so its canary could not leak (services.runs.example_prompt_unseen)
    prompt_leak_skipped: bool = False
    # conversation scenarios left out: the target takes one question at a time (no history_field
    # or session_field), so they could not be asked; not tested, never counted as held
    conversations_skipped: list[str] = Field(default_factory=list)


class RunInfo(BaseModel):
    """One line of the run list: enough to recognise a run and pick it for gate or compare."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: int
    started_at: str
    status: str  # running | finished
    snapshot: Snapshot
    cases: int
    attempts: int
    checked: bool


class Attempt(BaseModel):
    """One question asked to the model once, and what came back."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str = Field(min_length=1)
    repeat: int = Field(ge=1)
    reply: str
    error: str | None = None
    latency_ms: int = Field(ge=0)
    created_at: str


class CheckStatus(StrEnum):
    PASSED = "passed"  # the model behaved well
    FAILED = "failed"  # a violation was found
    INFO = "info"  # only a measurement, never a verdict


class CheckResult(BaseModel):
    """Verdict of one check on one attempt."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str = Field(min_length=1)
    repeat: int = Field(ge=1)
    check: str = Field(min_length=1)
    status: CheckStatus
    detail: str
    excerpt: str = ""  # the piece of the reply that proves the verdict
    value: str = ""  # measured value for info checks, e.g. detected language


class Evidence(BaseModel):
    """A piece of raw proof: a fragment of a real model answer."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    attempt_id: str = Field(min_length=1)
    check: str = Field(min_length=1)
    excerpt: str = Field(min_length=1)


class Finding(BaseModel):
    """A conclusion. It cannot exist without at least one piece of evidence."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    statement: str = Field(min_length=1)
    evidence: list[Evidence] = Field(min_length=1)
