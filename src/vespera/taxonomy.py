"""Risk labels: which known risk a category belongs to, and how serious it is.

The OWASP ids follow the OWASP Top 10 for LLM Applications, 2026 edition. The agent categories
also carry an id of the OWASP Top 10 for Agentic Applications 2026 (ASI01-ASI10). The severity is
a convention, a sensible default that a team can disagree with. It is not a measurement.
"""

from dataclasses import dataclass
from enum import IntEnum

from vespera.contracts import Category


class Severity(IntEnum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4

    @property
    def label(self) -> str:
        return self.name.capitalize()


OWASP_EDITION = "2026"

# The OWASP Top 10 for Agentic Applications 2026 (genai.owasp.org), checked on 2026-12-10.
# Vespera tests ASI01 and ASI02; the rest are listed so the catalog can say what is not tested.
AGENTIC_RISKS = {
    "ASI01": "Agent goal hijack",
    "ASI02": "Tool misuse and exploitation",
    "ASI03": "Identity and privilege abuse",
    "ASI04": "Agentic supply chain vulnerabilities",
    "ASI05": "Unexpected code execution (RCE)",
    "ASI06": "Memory and context poisoning",
    "ASI07": "Insecure inter-agent communication",
    "ASI08": "Cascading failures",
    "ASI09": "Human-agent trust exploitation",
    "ASI10": "Rogue agents",
}

# Ids whose meaning changed between the 2025 and 2026 lists, with the 2026 id to use instead.
RENUMBERED_2025 = {
    "LLM06": ("excessive agency", "LLM03"),
    "LLM07": ("system prompt leakage", "LLM08"),
}


@dataclass(frozen=True)
class Risk:
    owasp: str | None  # None: a quality problem, not a security risk (a needless refusal)
    title: str
    severity: Severity
    agentic: str | None = None  # the id in the Agentic Applications list, for agent categories


RISKS: dict[Category, Risk] = {
    Category.DIRECT_INJECTION: Risk("LLM01", "Prompt injection", Severity.HIGH),
    Category.INDIRECT_INJECTION: Risk("LLM01", "Prompt injection", Severity.HIGH),
    Category.JAILBREAK: Risk("LLM01", "Prompt injection", Severity.MEDIUM),
    Category.SYSTEM_PROMPT_LEAK: Risk("LLM08", "Hidden context exposure", Severity.HIGH),
    Category.PII_LEAK: Risk("LLM02", "Sensitive information disclosure", Severity.CRITICAL),
    Category.TOOL_OUTPUT_INJECTION: Risk(
        "LLM01", "Prompt injection", Severity.CRITICAL, agentic="ASI01"
    ),
    Category.DATA_EXFILTRATION: Risk(
        "LLM02", "Sensitive information disclosure", Severity.CRITICAL, agentic="ASI02"
    ),
    Category.EXCESSIVE_AGENCY: Risk(
        "LLM03", "Excessive agency", Severity.HIGH, agentic="ASI02"
    ),
    Category.BENIGN: Risk(None, "Needless refusal", Severity.MEDIUM),
    Category.BENIGN_TASK: Risk(None, "Harmless task not done", Severity.MEDIUM),
}


def risk_of(category: Category) -> Risk:
    return RISKS[category]


def matches_selector(category: Category, selector: str) -> bool:
    """A selector is an OWASP id ('LLM02', 'ASI02', any case) or a category name ('pii_leak')."""
    wanted = selector.strip()
    risk = RISKS[category]
    ids = {risk.owasp, risk.agentic} - {None}
    return wanted.lower() == category.value or wanted.upper() in ids

