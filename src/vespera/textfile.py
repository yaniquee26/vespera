"""Reading the text files people give Vespera: project file, scenarios, prompt, copied request."""

import codecs
from pathlib import Path


class NotTextError(OSError):
    """The file is there but is not text Vespera can read."""


def read_text(path: Path) -> str:
    """The text of a UTF-8 file, or of a UTF-16 one that says so in its first bytes (what `>`
    in Windows PowerShell writes). Raises OSError with a plain message for anything else."""
    with path.open("rb") as file:
        start = file.read(2)
    encoding = "utf-16" if start in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE) else "utf-8"
    try:
        return path.read_text(encoding=encoding)
    except UnicodeDecodeError as exc:
        raise NotTextError(
            f"{path} is not UTF-8 text: open it in an editor, save it with the encoding UTF-8 "
            "and try again"
        ) from exc
