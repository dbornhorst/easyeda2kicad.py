"""KiCad project helpers: locate the project and register its libraries."""

from __future__ import annotations

# Global imports
import re
from pathlib import Path

SYM_TABLE = "sym-lib-table"
FP_TABLE = "fp-lib-table"


def find_project(start: Path) -> Path | None:
    """Walk up from `start` to the first directory holding a *.kicad_pro."""
    start = start.resolve()
    for folder in (start, *start.parents):
        if any(folder.glob("*.kicad_pro")):
            return folder
    return None


def kiprjmod_uri(project_dir: Path, target: Path) -> str:
    """Express `target` as ${KIPRJMOD}/... when it lives inside the project,
    otherwise as an absolute POSIX path."""
    try:
        rel = target.resolve().relative_to(project_dir.resolve())
    except ValueError:
        return target.resolve().as_posix()
    return "${KIPRJMOD}/" + rel.as_posix()


def ensure_lib_table_entry(
    table_path: Path, nickname: str, uri: str, descr: str = "easyeda2kicad imports"
) -> bool:
    """Add a library to a project sym-lib-table / fp-lib-table.

    Creates the table if needed. Returns True if the table was changed,
    False if a library with this nickname is already registered.
    """
    root = "sym_lib_table" if table_path.name == SYM_TABLE else "fp_lib_table"
    entry = (
        f'  (lib (name "{nickname}")(type "KiCad")(uri "{uri}")'
        f'(options "")(descr "{descr}"))\n'
    )

    if not table_path.exists():
        table_path.write_text(f"({root}\n  (version 7)\n{entry})\n", encoding="utf-8")
        return True

    content = table_path.read_text(encoding="utf-8")
    if re.search(r'\(name\s+"?' + re.escape(nickname) + r'"?\s*\)', content):
        return False

    closing = content.rstrip().rfind(")")
    if closing == -1:
        raise ValueError(f"Malformed library table: {table_path}")
    head = content[:closing].rstrip("\n") + "\n"
    table_path.write_text(head + entry + ")\n", encoding="utf-8")
    return True
