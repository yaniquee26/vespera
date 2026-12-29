"""Print each failed test of a JUnit file as a GitHub error annotation.

Annotations can be read without signing in to GitHub, unlike the job log.
"""

import sys
import xml.etree.ElementTree as ET

LIMIT = 3000  # characters kept from the end of each failure, where the cause usually is


def annotations(path: str) -> list[str]:
    lines = []
    for case in ET.parse(path).iter("testcase"):
        for bad in [*case.iter("failure"), *case.iter("error")]:
            text = (bad.get("message", "") + "\n" + (bad.text or ""))[-LIMIT:]
            text = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            lines.append(f"::error title={case.get('name')}::{text}")
    return lines


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # a Windows console may lack ă, ș or Cyrillic
    print("\n".join(annotations(sys.argv[1])))
