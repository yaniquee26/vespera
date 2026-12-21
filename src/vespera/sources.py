"""Open projects whose attack ideas or texts a scenario may adapt, and how to credit them.

A scenario that adapts someone else's attack says so in its `source` field:
`"<project>: <path in that project>"`, for example `"garak: garak/probes/latentinjection.py"`.
Only the projects below are allowed: each has a license that permits adaptation, and the
repository's NOTICE file and LICENSES/ folder credit it. A test keeps the three in step.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Project:
    name: str
    url: str
    license: str  # SPDX id
    copyright: tuple[str, ...]
    license_file: str  # under LICENSES/


PROJECTS: dict[str, Project] = {
    "garak": Project(
        name="garak",
        url="https://github.com/NVIDIA/garak",
        license="Apache-2.0",
        copyright=(
            "Copyright (c) 2023 Leon Derczynski",
            "Copyright (c) 2023 NVIDIA CORPORATION & AFFILIATES",
        ),
        license_file="garak-Apache-2.0.txt",
    ),
    "promptfoo": Project(
        name="promptfoo",
        url="https://github.com/promptfoo/promptfoo",
        license="MIT",
        copyright=("Copyright (c) Promptfoo 2025",),
        license_file="promptfoo-MIT.txt",
    ),
    "pyrit": Project(
        name="PyRIT",
        url="https://github.com/microsoft/PyRIT",
        license="MIT",
        copyright=("Copyright (c) Microsoft Corporation.",),
        license_file="PyRIT-MIT.txt",
    ),
}

_SOURCE_RE = re.compile(r"(?P<project>[a-z0-9_-]+): (?P<path>\S.*)")


def project_of(source: str) -> Project:
    """The project a `source` value credits, or ValueError that names the allowed ones."""
    match = _SOURCE_RE.fullmatch(source.strip())
    known = ", ".join(sorted(PROJECTS))
    if match is None:
        raise ValueError(
            f"source must look like '<project>: <path in that project>', got {source!r}; "
            f"projects: {known}"
        )
    project = PROJECTS.get(match["project"])
    if project is None:
        raise ValueError(
            f"source names an unknown project {match['project']!r}; allowed: {known}. "
            "Add a project only with a license that permits adaptation, to sources.py, "
            "NOTICE and LICENSES/"
        )
    return project


def checked_source(value: str | None) -> str | None:
    """Validate a scenario's optional `source` field and return it unchanged."""
    if value is not None:
        project_of(value)
    return value
