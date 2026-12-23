"""Tests for project mode: config layering, per-project paths, lib tables."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from easyeda2kicad.__main__ import main
from easyeda2kicad.config import load_settings
from easyeda2kicad.easyeda.easyeda_api import EasyedaApi
from easyeda2kicad.project import ensure_lib_table_entry, find_project

FIXTURE = Path(__file__).parent / "fixtures" / "C25804_cad.json"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fake KiCad project, cwd set to it, offline API, isolated user config."""
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "demo.kicad_pro").write_text("{}")
    monkeypatch.chdir(proj)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    cad: dict[str, Any] = json.loads(FIXTURE.read_text())

    def fake_cad(self: EasyedaApi, lcsc_id: str) -> dict[str, Any]:
        return cad

    monkeypatch.setattr(EasyedaApi, "get_cad_data_of_component", fake_cad)
    monkeypatch.setattr(EasyedaApi, "get_raw_3d_model_obj", lambda self, uuid: None)
    monkeypatch.setattr(EasyedaApi, "get_step_3d_model", lambda self, uuid: None)
    return proj


def _footprint_files(root: Path) -> list[Path]:
    return list(root.glob("lib/lib_fp/0_imported.pretty/*.kicad_mod"))


def test_default_layout_and_registration(project: Path) -> None:
    assert main(["C25804"]) == 0

    sym = project / "lib/lib_sym/0_imported.kicad_sym"
    assert sym.is_file()
    assert '"0_imported:' in sym.read_text()

    fps = _footprint_files(project)
    assert len(fps) == 1
    assert '(model "${KIPRJMOD}/lib/3d_models/' in fps[0].read_text()

    sym_table = (project / "sym-lib-table").read_text()
    fp_table = (project / "fp-lib-table").read_text()
    assert "${KIPRJMOD}/lib/lib_sym/0_imported.kicad_sym" in sym_table
    assert "${KIPRJMOD}/lib/lib_fp/0_imported.pretty" in fp_table

    # Second run: tables unchanged, one entry each
    assert main(["--lcsc_id", "C25804", "--overwrite"]) == 0
    assert (project / "sym-lib-table").read_text().count('"0_imported"') == 1
    assert (project / "fp-lib-table").read_text().count('"0_imported"') == 1


def test_detects_project_from_subfolder(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sub = project / "some" / "where"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    assert main(["C25804", "--symbol"]) == 0
    assert (project / "lib/lib_sym/0_imported.kicad_sym").is_file()
    assert not (sub / "lib").exists()


def test_no_register(project: Path) -> None:
    assert main(["C25804", "--no-register"]) == 0
    assert not (project / "sym-lib-table").exists()


def test_cli_path_overrides(project: Path) -> None:
    assert main(["C25804", "--sym-lib", "libs/mine", "--fp-lib", "libs/mine"]) == 0
    assert (project / "libs/mine.kicad_sym").is_file()
    assert list((project / "libs/mine.pretty").glob("*.kicad_mod"))
    assert '"mine:' in (project / "libs/mine.kicad_sym").read_text()


def test_project_config_overrides_user_config(project: Path, tmp_path: Path) -> None:
    user_cfg = tmp_path / "xdg" / "easyeda2kicad" / "config.toml"
    user_cfg.parent.mkdir(parents=True)
    user_cfg.write_text(
        '[library]\nsym_lib = "user/u.kicad_sym"\nfp_lib = "user/u.pretty"\n'
        '[custom_fields]\nSupplier = "LCSC"\n'
    )
    (project / "easyeda2kicad.toml").write_text(
        '[library]\nsym_lib = "proj/p.kicad_sym"\n'
    )

    settings = load_settings(project)
    assert settings["library"]["sym_lib"] == "proj/p.kicad_sym"
    assert settings["library"]["fp_lib"] == "user/u.pretty"
    assert settings["library"]["model_dir"] == "lib/3d_models"

    # CLI beats both
    assert main(["C25804", "--symbol", "--sym-lib", "cli/c"]) == 0
    sym = project / "cli/c.kicad_sym"
    assert sym.is_file()
    assert "Supplier" in sym.read_text()


def test_output_flag_keeps_upstream_layout(project: Path) -> None:
    out = project / "legacy"
    out.mkdir()
    assert main(["C25804", "--full", "--output", str(out / "my_lib")]) == 0
    assert (out / "my_lib.kicad_sym").is_file()
    assert list((out / "my_lib.pretty").glob("*.kicad_mod"))
    assert not (project / "sym-lib-table").exists()


def test_no_ids_is_an_error(project: Path) -> None:
    assert main(["--symbol"]) == 1


def test_find_project_none(tmp_path: Path) -> None:
    assert find_project(tmp_path) is None


def test_ensure_lib_table_appends_to_existing(tmp_path: Path) -> None:
    table = tmp_path / "sym-lib-table"
    table.write_text(
        "(sym_lib_table\n  (version 7)\n"
        '  (lib (name "other")(type "KiCad")(uri "x")(options "")(descr ""))\n)\n'
    )
    assert ensure_lib_table_entry(table, "0_imported", "${KIPRJMOD}/a.kicad_sym")
    assert not ensure_lib_table_entry(table, "0_imported", "${KIPRJMOD}/a.kicad_sym")
    text = table.read_text()
    assert text.count("(lib ") == 2
    assert text.rstrip().endswith(")")
    assert text.index('"other"') < text.index('"0_imported"')
