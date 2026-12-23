"""KiCad 10 IPC plugin: import LCSC parts into the open project.

KiCad runs this in its own plugin venv (KiCad's bundled Python 3.9) with
kicad-python installed. The conversion itself is done by the
`easyeda2kicad` CLI (installed with `make install`), so this script only:
  1. asks KiCad for the open project's folder,
  2. prompts for LCSC IDs (macOS dialog),
  3. runs `easyeda2kicad <ids> --project <dir>`,
  4. shows the result.

In the prompt, words starting with "-" are passed through as CLI flags,
e.g. "C2040 C20197 --overwrite".
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

TITLE = "easyeda2kicad"


def _osascript(
    *lines: str, args: tuple[str, ...] = ()
) -> subprocess.CompletedProcess[str]:
    cmd = ["osascript"]
    for line in lines:
        cmd += ["-e", line]
    return subprocess.run(cmd + list(args), capture_output=True, text=True, check=False)


def ask(prompt: str) -> Optional[str]:
    res = _osascript(
        "on run argv",
        f'display dialog (item 1 of argv) default answer "" with title "{TITLE}"'
        ' buttons {"Cancel", "Import"} default button "Import"',
        "text returned of result",
        "end run",
        args=(prompt,),
    )
    if res.returncode != 0:  # Cancel
        return None
    answer: str = res.stdout.strip()
    return answer


def show(message: str, error: bool = False) -> None:
    if len(message) > 1800:
        message = "…" + message[-1800:]
    icon = "stop" if error else "note"
    _osascript(
        "on run argv",
        f'display dialog (item 1 of argv) with title "{TITLE}"'
        f' buttons {{"OK"}} default button "OK" with icon {icon}',
        "end run",
        args=(message,),
    )


def project_dir() -> Optional[Path]:
    from kipy import KiCad
    from kipy.proto.common.types import DocumentType

    kicad = KiCad()
    for doc_type in (
        DocumentType.DOCTYPE_PCB,
        DocumentType.DOCTYPE_SCHEMATIC,
        DocumentType.DOCTYPE_PROJECT,
    ):
        try:
            docs = kicad.get_open_documents(doc_type)
        except Exception:  # document type not supported by this KiCad
            continue
        for doc in docs:
            path = kicad.get_project(doc).path
            if path:
                p = Path(path)
                return p.parent if p.suffix == ".kicad_pro" else p
    return None


def find_cli() -> Optional[str]:
    candidates = [
        shutil.which("easyeda2kicad"),
        str(Path.home() / ".local" / "bin" / "easyeda2kicad"),
    ]
    for c in candidates:
        if c and os.access(c, os.X_OK):
            return c
    return None


def main() -> int:
    cli = find_cli()
    if cli is None:
        show(
            "The easyeda2kicad command was not found.\n\n"
            "Run `make install` in your easyeda2kicad repo.",
            error=True,
        )
        return 1

    try:
        proj = project_dir()
    except Exception as err:
        show(f"Could not talk to KiCad:\n{err}", error=True)
        return 1
    if proj is None:
        show("No open KiCad project found.", error=True)
        return 1

    text = ask(f"LCSC part number(s) to import into\n{proj}/lib\n\ne.g. C2040 C20197")
    if not text:
        return 0
    words = [w for w in re.split(r"[\s,;]+", text) if w]
    ids = [w.upper() for w in words if not w.startswith("-")]
    flags = [w for w in words if w.startswith("-")]

    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PYTHONEXECUTABLE")
    }
    env["PATH"] = os.pathsep.join(
        [
            str(Path.home() / ".local" / "bin"),
            "/opt/homebrew/bin",
            "/usr/local/bin",
            env.get("PATH", "/usr/bin:/bin"),
        ]
    )
    res = subprocess.run(
        [cli, *ids, *flags, "--project", str(proj)],
        capture_output=True,
        text=True,
        cwd=str(proj),
        env=env,
        check=False,
    )
    log = (res.stdout + res.stderr).strip()

    if res.returncode == 0:
        made = [
            line.strip()
            for line in log.splitlines()
            if "name" in line.lower() and ":" in line
        ]
        summary = "\n".join(made) if made else log
        show(
            f"Imported {', '.join(ids)}\n\n{summary}\n\n"
            "If the libraries were just added to this project, close and reopen"
            " the project so KiCad loads them."
        )
    else:
        show(f"Import failed (exit {res.returncode}):\n\n{log}", error=True)
    return res.returncode


if __name__ == "__main__":
    sys.exit(main())
