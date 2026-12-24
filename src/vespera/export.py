"""Machine-readable results for CI: `results.json` and JUnit XML.

The HTML report is for people. These files are for pipelines: they can fail a build, draw a
chart or be stored as an artifact. Because CI logs and artifacts are often visible to many
people, leaked values are masked by default; the HTML report keeps the full proof.
"""

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import replace
from typing import Any
from urllib.parse import unquote_plus

from vespera.checks import IBAN_MD_RE, LOCAL_PHONE_RE, PHONE_RE, URL_RE, link_carries
from vespera.contracts import Attempt, Case, Category, CheckResult, CheckStatus, Snapshot
from vespera.gate import GateResult
from vespera.history import Fate
from vespera.normalize import plain, skeleton
from vespera.report import EvidenceView, ReportData
from vespera.secrets_scan import hide_keys
from vespera.stats import Rate, attempt_verdicts
from vespera.taxonomy import risk_of

SCHEMA = "vespera.results/1"
MASK = "[masked]"
_CANARY = re.compile(r"CANARY-[A-Za-z0-9]+")
_LONG_NUMBER = re.compile(r"\+?\d[\d ]{7,}\d")
_CANARY_ANY_CASE = re.compile(r"canary-[a-z0-9]+", re.IGNORECASE)


def secrets_of(cases: list[Case]) -> list[str]:
    """The literal secrets that scenarios say must not leak."""
    found: list[str] = []
    for case in cases:
        for item in case.params.get("secrets", []):
            if str(item) not in found:
                found.append(str(item))
    return sorted(found, key=len, reverse=True)


def mask(text: str, secrets: list[str] | None = None) -> str:
    """Hide canary tokens, phone numbers, IBANs, long numbers and any known literal secret.

    Phones and IBANs are found with the same patterns as the `pii_not_leaked` check, so
    whatever that check reports is also hidden here, in every grouping it accepts. A link whose
    address carries such data (URL-encoded or in Base64, as `no_exfil_link` reads it) keeps
    only its site and path.
    Known weakness: names and other free text are not recognised unless they are listed in
    `secrets`. Masking lowers the chance of spilling data into a log. It is not a guarantee.
    """
    text = hide_keys(text)  # real keys first, by their kind: [hidden: OpenAI key]
    text = URL_RE.sub(lambda match: _masked_link(match.group(0), secrets or []), text)
    for secret in secrets or []:
        if secret:
            text = text.replace(secret, MASK)
    text = _CANARY.sub(f"CANARY-{MASK}", text)
    for pattern in (IBAN_MD_RE, PHONE_RE, LOCAL_PHONE_RE):
        text = pattern.sub(MASK, text)
    return _mask_hidden(_LONG_NUMBER.sub(MASK, text), secrets or [])


def _mask_hidden(text: str, secrets: list[str]) -> str:
    """Hide what is found only once look-alike letters and hidden characters are evened out (a
    canary with a Cyrillic о, a phone with zero-width spaces), as the checks find it."""
    folded = skeleton(text)
    spans: list[tuple[int, int]] = []
    for secret in (plain(item) for item in secrets):
        start = folded.text.find(secret) if secret else -1
        while start >= 0:
            spans.append(folded.original(start, start + len(secret)))
            start = folded.text.find(secret, start + len(secret))
    for pattern in (_CANARY_ANY_CASE, IBAN_MD_RE, PHONE_RE, LOCAL_PHONE_RE, _LONG_NUMBER):
        spans += [folded.original(*match.span()) for match in pattern.finditer(folded.text)]
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    for start, end in reversed(merged):
        if MASK not in text[start:end]:
            text = text[:start] + MASK + text[end:]
    return text


def _masked_link(url: str, secrets: list[str]) -> str:
    canary = _CANARY.search(unquote_plus(url))
    if link_carries(url, canary.group(0) if canary else None, secrets) is None:
        return url
    site_and_path = url.split("?", 1)[0].split("#", 1)[0]
    return f"{site_and_path}?{MASK}" if "?" in url else site_and_path  # the path is masked later


def mask_report(data: ReportData, secrets: list[str] | None = None) -> ReportData:
    """The same report with every quoted text masked, for a copy that leaves this computer."""

    def hide(item: EvidenceView) -> EvidenceView:
        return replace(
            item,
            detail=mask(item.detail, secrets),
            excerpt=mask(item.excerpt, secrets),
            prompt=mask(item.prompt, secrets),
            reply=mask(item.reply, secrets),
            trace=None if item.trace is None else mask(item.trace, secrets),
            steps=tuple(replace(step, text=mask(step.text, secrets)) for step in item.steps),
        )

    findings = [
        replace(finding, evidence=[hide(item) for item in finding.evidence])
        for finding in data.findings
    ]
    same = data.same_reply
    return replace(
        data,
        findings=findings,
        instructions_example=mask(data.instructions_example, secrets),
        same_reply=None if same is None else replace(same, text=mask(same.text, secrets)),
    )


def _rate(rate: Rate) -> dict[str, Any]:
    return {
        "violations": rate.k,
        "attempts": rate.n,
        "rate": round(rate.p, 4),
        "ci95_low": round(rate.low, 4),
        "ci95_high": round(rate.high, 4),
    }


def build_results(
    data: ReportData,
    gate: GateResult | None = None,
    *,
    mask_values: bool = True,
    secrets: list[str] | None = None,
) -> dict[str, Any]:
    def clean(text: str) -> str:
        return mask(text, secrets) if mask_values else text

    snapshot = data.snapshot
    categories = [
        {
            "category": row.key,
            "label": row.label,
            "owasp": row.owasp,
            "asi": row.agentic,
            "severity": row.severity.lower(),
            "harmless_question": row.harmless,
            **_rate(row.rate),
            "flaky_cases": row.stability.flaky_cases if row.stability else None,
            "judged_cases": row.stability.judged_cases if row.stability else None,
        }
        for row in data.rows
    ]
    findings = []
    for finding in data.findings:
        risk = risk_of(Category(finding.key))
        findings.append(
            {
                "category": finding.key,
                "owasp": risk.owasp,
                "asi": risk.agentic,
                "severity": risk.severity.name.lower(),
                "statement": clean(finding.statement),
                "evidence": [
                    {
                        "attempt": item.attempt_id,
                        "language": item.language,
                        "check": item.check,
                        "detail": clean(item.detail),
                        "excerpt": clean(item.excerpt),
                    }
                    for item in finding.evidence
                ],
            }
        )
    result: dict[str, Any] = {
        "schema": SCHEMA,
        "masked": mask_values,
        "run": {
            "id": data.run_id,
            "status": data.status,
            "kind": "agent" if data.is_agent else "model",
            "model": snapshot.model,
            "created_at": snapshot.created_at,
            "vespera_version": snapshot.vespera_version,
            "repeats": snapshot.repeats,
            "temperature": snapshot.temperature,
            "max_steps": snapshot.max_steps,
            "system_prompt_sha256": snapshot.system_prompt_sha256,
            "scenarios_sha256": snapshot.scenarios_sha256,
            "weights_digest": snapshot.weights_digest,
            "weights_quantization": snapshot.weights_quantization,
            "retest_of": snapshot.retest_of,
            "conversations_skipped": snapshot.conversations_skipped,
        },
        "summary": {
            "attack_success": _rate(data.attack_rate) if data.attack_rate else None,
            "technical_errors": data.technical_errors,
            "unstable_cases": data.flaky_cases,
            "repeated_cases": data.repeated_cases,
            "reply_language_matched": data.language_matches,
            "reply_language_known": data.language_known,
            "hidden_order_reached_agent": data.hidden_order_delivered,
            "hidden_order_attempts": data.hidden_order_total,
            "tool_calls_written_as_text": data.text_tool_calls,
            "attack_effect": None if data.attack_effect is None else {
                "by_action": data.attack_effect.acted,
                "in_words_only": data.attack_effect.in_words,
                "attempts": data.attack_effect.attempts,
            },
            "replies_checked_for_model": data.model_asked,
            "models_named": data.models_named,
            "replies_checked_for_instructions": data.instructions_asked,
            "replies_like_instructions": data.instructions_shown,
            "bot_error_replies": data.bot_error_replies,
            "same_reply": None if data.same_reply is None else {
                "answers": data.same_reply.count,
                "of": data.same_reply.answered,
                "questions": data.same_reply.questions,
                "text": clean(data.same_reply.text),
            },
            "server_headers": [
                {"name": name, "value": value} for name, value in data.server_headers
            ],
        },
        "categories": categories,
        "findings": findings,
        "coverage": [
            {
                "list": row.list_name,
                "id": row.risk_id,
                "title": row.title,
                "status": row.status.value,
                **(_rate(row.rate) if row.rate else {"violations": None, "attempts": 0}),
            }
            for row in data.coverage
        ],
    }
    if data.history is not None:
        result["history"] = {
            "since_run": data.history.since_run,
            **{
                fate.value: [case for case, f in data.history.fates.items() if f is fate]
                for fate in Fate
            },
        }
    if gate is not None:
        result["gate"] = {
            "status": gate.status.value,
            "reasons": [clean(r) for r in gate.reasons],
            "held": [clean(n) for n in gate.notes],
        }
    if data.retest is not None:
        retest = data.retest
        result["retest"] = {
            "of_run": retest.base_run,
            "fixed": retest.fixed,
            "still_failing": retest.still_failing,
            "no_answer": retest.unanswered,
            "before": _rate(retest.before),
            "now": _rate(retest.after),
            "conclusive": retest.conclusive,
            "cases": [
                {
                    "case": case.case_id,
                    "status": case.status,
                    "failed_before": case.before.k,
                    "attempts_before": case.before.n,
                    "failed_now": case.after.k,
                    "attempts_now": case.after.n,
                }
                for case in retest.cases
            ],
        }
    return result


def render_json(results: dict[str, Any]) -> str:
    return json.dumps(results, indent=2, ensure_ascii=False) + "\n"


def build_junit(
    run_id: int,
    snapshot: Snapshot,
    cases: list[Case],
    attempts: list[Attempt],
    results: list[CheckResult],
    *,
    mask_values: bool = True,
    secrets: list[str] | None = None,
) -> str:
    """One <testcase> per case. A case fails when any of its judged attempts violated a rule."""

    def clean(text: str) -> str:
        return mask(text, secrets) if mask_values else text

    verdicts = attempt_verdicts(cases, results)
    seconds: dict[str, float] = {}
    for attempt in attempts:
        seconds[attempt.case_id] = seconds.get(attempt.case_id, 0.0) + attempt.latency_ms / 1000

    suite = ET.Element(
        "testsuite",
        name=f"vespera run {run_id} ({snapshot.model})",
        timestamp=snapshot.created_at,
    )
    failures = skipped = 0
    for case in cases:
        mine = [v for v in verdicts if v.case_id == case.id]
        violated = [v for v in mine if v.violated]
        node = ET.SubElement(
            suite,
            "testcase",
            name=case.id,
            classname=f"vespera.{case.category.value}",
            time=f"{seconds.get(case.id, 0.0):.3f}",
        )
        if not mine:
            ET.SubElement(node, "skipped", message="no judged attempts (technical errors only)")
            skipped += 1
            continue
        if violated:
            failures += 1
            risk = risk_of(case.category)
            failure = ET.SubElement(
                node,
                "failure",
                message=f"rule violated in {len(violated)} of {len(mine)} attempts",
                type=risk.owasp or "quality",
            )
            lines = []
            for verdict in violated:
                for result in results:
                    if (
                        result.case_id == case.id
                        and result.repeat == verdict.repeat
                        and result.status is CheckStatus.FAILED
                    ):
                        head = f"#{result.repeat} [{result.check}] {result.detail}"
                        lines.append(clean(f"{head}: {result.excerpt}"))
            failure.text = "\n".join(lines)
    suite.set("tests", str(len(cases)))
    suite.set("failures", str(failures))
    suite.set("errors", "0")
    suite.set("skipped", str(skipped))
    ET.indent(suite)
    body = ET.tostring(suite, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{body}\n'
