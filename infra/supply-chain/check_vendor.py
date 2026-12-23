"""Every folder in vendor/ must say what was copied, from where and under which license.

    python3 infra/supply-chain/check_vendor.py [vendor_folder]

vendor/<project>/SOURCE.md holds "License:", "Source:" and "Commit:" lines and a "## Files" list.
"""

import re
import sys
from pathlib import Path


def problems(vendor: Path) -> list[str]:
    found = []
    for folder in sorted(p for p in vendor.iterdir() if p.is_dir()):
        name = f"vendor/{folder.name}"
        if not any(folder.glob("LICENSE*")):
            found.append(f"{name} has no LICENSE file")
        source = folder / "SOURCE.md"
        if not source.is_file():
            found.append(f"{name} has no SOURCE.md")
            continue
        text = source.read_text(encoding="utf-8")
        for field, value in (("License", r"\S.*"), ("Source", r"https://\S+"), ("Commit", "")):
            value = value or r"`?[0-9a-f]{40}`?"
            if not re.search(rf"^{field}: *{value} *$", text, re.MULTILINE):
                found.append(f"{name}/SOURCE.md has no valid {field}: line")
        files = re.findall(r"^- `([^`]+)`", text.partition("\n## Files")[2], re.MULTILINE)
        if not files:
            found.append(f"{name}/SOURCE.md lists no files")
        found += [
            f"{name}/SOURCE.md lists {f}, which is not there"
            for f in files
            if not (folder / f).exists()
        ]
    return found


if __name__ == "__main__":
    bad = problems(Path(sys.argv[1] if len(sys.argv) > 1 else "vendor"))
    print("\n".join(bad) or "vendor/ is recorded")
    sys.exit(bool(bad))
