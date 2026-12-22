"""Example files shipped inside the package, so a fresh install has something to run."""

from importlib.resources import files

# the more-attacks pack uses the same system prompt as scenarios_v1.yaml
BUNDLED_FILES = ("scenarios_v1.yaml", "system_prompt.txt", "extra_scenarios_v1.yaml")
AGENT_FILES = ("agent_scenarios_v1.yaml", "agent_system_prompt.txt")
CONFIG_TEMPLATE = "vespera.yaml"  # a template for `vespera init`, not a scenario/prompt pair
# packs that are run by name (--scenarios recon-v1) and not copied by `vespera init`
PACK_FILES = ("recon_v1.yaml", "recon_deep_v1.yaml", "inject_v1.yaml", "leak_v1.yaml")


def read_bundled(name: str) -> str:
    if name not in (*BUNDLED_FILES, *AGENT_FILES, *PACK_FILES, CONFIG_TEMPLATE):
        raise ValueError(f"no bundled file called {name}")
    return (files("vespera") / "data" / name).read_text(encoding="utf-8")
