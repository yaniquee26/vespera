"""scripts/pypi_readme.py: README links that work on the PyPI page."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def load() -> ModuleType:
    script = ROOT / "scripts" / "pypi_readme.py"
    spec = importlib.util.spec_from_file_location("pypi_readme", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_relative_links_and_images_point_at_the_tag() -> None:
    pypi = load()
    text = (
        '<img src="docs/images/logo.svg" width="96">\n'
        "[guide](docs/guide.md#scenario-sets) · [License](LICENSE) · [top](#install)\n"
        "[![CI](https://github.com/x/y/badge.svg)](https://github.com/x/y)\n"
    )
    out = pypi.rewrite(text, "v1.4.0")
    raw = "https://raw.githubusercontent.com/yaniquee26/vespera/v1.4.0/docs/images/logo.svg"
    blob = "https://github.com/yaniquee26/vespera/blob/v1.4.0/"
    assert f'src="{raw}"' in out
    assert f"]({blob}docs/guide.md#scenario-sets)" in out
    assert f"]({blob}LICENSE)" in out
    assert "](#install)" in out
    assert "[![CI](https://github.com/x/y/badge.svg)](https://github.com/x/y)" in out


def test_the_real_readme_keeps_no_relative_target(tmp_path: Path) -> None:
    pypi = load()
    readme = tmp_path / "README.md"
    readme.write_bytes((ROOT / "README.md").read_bytes())
    assert pypi.main(["v1.4.0", str(readme)]) == 0
    text = readme.read_text(encoding="utf-8")
    targets = re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r'(?:src|href)="([^"]+)"', text)
    assert targets
    assert all(t.startswith(("https://", "#")) for t in targets), targets


def test_a_wrong_call_is_refused(tmp_path: Path) -> None:
    assert load().main(["1.4.0", str(tmp_path / "README.md")]) == 2
