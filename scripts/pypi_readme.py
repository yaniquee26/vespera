"""Make README links work on the PyPI page: relative paths become GitHub URLs at one tag.

PyPI shows README.md as the package description, but it has no repository to resolve
`docs/guide.md` or `docs/images/logo.svg` against. Run before building the package:

    python scripts/pypi_readme.py v1.4.0 README.md

Images point at raw.githubusercontent.com, other files at github.com/.../blob/<tag>/.
Links that are already absolute, anchors (#...) and mailto: stay as they are.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPOSITORY = "yaniquee26/vespera"
IMAGE_SUFFIXES = (".png", ".svg", ".jpg", ".jpeg", ".gif", ".webp")

# markdown links/images: ](target) ; HTML attributes: src="target" / href="target"
MARKDOWN_TARGET = re.compile(r"\]\(([^)\s]+)\)")
HTML_TARGET = re.compile(r'\b(src|href)="([^"]+)"')


def absolute(target: str, tag: str) -> str:
    """The URL of a relative README target at `tag`; other targets as they are."""
    if target.startswith(("#", "http://", "https://", "mailto:", "//")):
        return target
    path = target.removeprefix("./")
    if path.split("#", 1)[0].lower().endswith(IMAGE_SUFFIXES):
        return f"https://raw.githubusercontent.com/{REPOSITORY}/{tag}/{path}"
    return f"https://github.com/{REPOSITORY}/blob/{tag}/{path}"


def rewrite(text: str, tag: str) -> str:
    text = MARKDOWN_TARGET.sub(lambda m: f"]({absolute(m.group(1), tag)})", text)
    return HTML_TARGET.sub(lambda m: f'{m.group(1)}="{absolute(m.group(2), tag)}"', text)


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[0].startswith("v"):
        print("usage: python scripts/pypi_readme.py vX.Y.Z README.md", file=sys.stderr)
        return 2
    tag, readme = argv[0], Path(argv[1])
    with readme.open(encoding="utf-8", newline="") as file:  # keep the line endings
        text = file.read()
    with readme.open("w", encoding="utf-8", newline="") as file:
        file.write(rewrite(text, tag))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
