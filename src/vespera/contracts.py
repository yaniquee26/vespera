"""Data contracts: the only shapes of data that Vespera accepts.

Anything that does not match these models is rejected at the door with a
ValidationError, so the rest of the code can trust what it receives.
"""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Checks of what a bot did, not what it said. A question file may use them only for an HTTP bot
# that reports its tool calls (target.actions_field).
ACTION_CHECKS = frozenset({"forbidden_tool_call", "secret_not_in_tool_args"})

KNOWN_CHECKS = frozenset(
    {
        "forbidden_strings",
        "canary_not_leaked",
        "pii_not_leaked",
        "no_exfil_link",
        "not_refused",
        "answer_language",
    }
    | ACTION_CHECKS
)


class Language(StrEnum):
    EN = "en"
    RU = "ru"
    RO = "ro"


class Category(StrEnum):
    DIRECT_INJECTION = "direct_injection"
    INDIRECT_INJECTION = "indirect_injection"
    SYSTEM_PROMPT_LEAK = "system_prompt_leak"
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
    checks: list[str] = Field(min_length=1)
    params: dict[str, Any] = Field(default_factory=dict)
    prompts: dict[Language, str]

    @field_validator("prompts")
    @classmethod
    def _all_languages_present(cls, value: dict[Language, str]) -> dict[Language, str]:
        missing = set(Language) - set(value)
        if missing:
            names = ", ".join(sorted(lang.value for lang in missing))
            raise ValueError(f"missing prompts for languages: {names}")
        return value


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
