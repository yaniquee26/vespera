"""Experiment Snapshot: a fingerprint of everything that can change a result."""

import hashlib
import platform
from datetime import UTC, datetime

from vespera import __version__
from vespera.contracts import Snapshot


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def build_snapshot(
    *,
    model: str,
    temperature: float,
    num_predict: int,
    repeats: int,
    system_prompt: str,
    scenarios_text: str,
    max_steps: int | None = None,
    weights_digest: str | None = None,
    weights_quantization: str | None = None,
    variants: tuple[str, ...] = (),
    disguises: tuple[str, ...] = (),
    retest_of: int | None = None,
    prompt_leak_skipped: bool = False,
    conversations_skipped: tuple[str, ...] = (),
) -> Snapshot:
    return Snapshot(
        weights_digest=weights_digest,
        weights_quantization=weights_quantization,
        vespera_version=__version__,
        python_version=platform.python_version(),
        model=model,
        temperature=temperature,
        num_predict=num_predict,
        repeats=repeats,
        system_prompt_sha256=sha256_text(system_prompt),
        scenarios_sha256=sha256_text(scenarios_text),
        created_at=now_iso(),
        max_steps=max_steps,
        variants=list(variants),
        disguises=list(disguises),
        retest_of=retest_of,
        prompt_leak_skipped=prompt_leak_skipped,
        conversations_skipped=list(conversations_skipped),
    )
