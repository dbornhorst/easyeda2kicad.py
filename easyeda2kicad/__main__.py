from __future__ import annotations

# Global imports
import argparse
import ctypes
import logging
import sys
from pathlib import Path
from typing import Any

# Local imports
from ._version import __version__
from .config import load_settings
from .easyeda.easyeda_api import EasyedaApi
from .easyeda.easyeda_importer import (
    Easyeda3dModelImporter,
    EasyedaFootprintImporter,
    EasyedaSymbolImporter,
)
from .easyeda.easyeda_svg_renderer import render_footprint_svg, render_symbol_svg
from .easyeda.parameters_easyeda import EeSymbol
from .kicad.export_kicad_3d_model import Exporter3dModelKicad
from .kicad.export_kicad_footprint import ExporterFootprintKicad
from .kicad.export_kicad_symbol import ExporterSymbolKicad
from .project import (
    FP_TABLE,
    SYM_TABLE,
    ensure_lib_table_entry,
    find_project,
    kiprjmod_uri,
)


def parse_custom_fields(custom_field_args: list[str]) -> dict[str, str]:
    custom_fields: dict[str, str] = {}
    for custom_field in custom_field_args:
        key, separator, value = custom_field.partition(":")
        key = key.strip()
        value = value.strip()
        if not separator:
            raise ValueError(
                f'Invalid custom field "{custom_field}". Expected KEY:VALUE.'
            )
        if not key:
            raise ValueError(
                f'Invalid custom field "{custom_field}". Key must not be empty.'
            )
        custom_fields[key] = value
    return custom_fields


def get_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "A Python script that convert any electronic components from LCSC or"
            " EasyEDA to a Kicad library"
        )
    )

    parser.add_argument(
        "lcsc_ids", help="LCSC id(s), e.g. C2040 C20197", type=str, nargs="*"
    )

    parser.add_argument(
        "--lcsc_id", help="LCSC id(s)", required=False, type=str, nargs="+"
    )

    parser.add_argument(
        "--symbol", help="Get symbol of this id", required=False, action="store_true"
    )

    parser.add_argument(
        "--footprint",
        help="Get footprint of this id",
        required=False,
        action="store_true",
    )

    parser.add_argument(
        "--3d",
        help="Get the 3d model of this id",
        required=False,
        action="store_true",
    )

    parser.add_argument(
        "--full",
        help="Get the symbol, footprint and 3d model of this id",
        required=False,
        action="store_true",
    )

    parser.add_argument(
        "--svg",
        help="Export symbol and footprint as SVG (from raw API data, no KiCad conversion)",
        required=False,
        action="store_true",
    )

    parser.add_argument(
        "--output",
        required=False,
        metavar="file.kicad_sym",
        help="Output file",
        type=str,
    )

    parser.add_argument(
        "--overwrite",
        required=False,
        default=None,
        help=(
            "overwrite symbol, footprint, and 3D model if there is already a component"
            " with this lcsc_id"
        ),
        action="store_true",
    )

    parser.add_argument(
        "--project-relative",
        required=False,
        help="Sets the 3D file path stored relative to the project",
        action="store_true",
    )

    parser.add_argument(
        "--debug",
        help="set the logging level to debug",
        required=False,
        default=False,
        action="store_true",
    )

    parser.add_argument(
        "--use-cache",
        dest="use_cache",
        help="cache API responses in .easyeda_cache/ to avoid repeated network requests",
        required=False,
        default=None,
        action="store_true",
    )

    parser.add_argument(
        "--custom-field",
        dest="custom_field",
        nargs="+",
        default=[],
        metavar="KEY:VALUE",
        help="Add custom symbol properties, e.g. --custom-field 'Mfr:TI' 'Package:SOT-23'",
    )

    # ---- Project mode (fork additions) ----
    project = parser.add_argument_group(
        "project mode",
        "Used when run inside a KiCad project (a folder with a .kicad_pro, or"
        " --project) and --output is not given. Paths are relative to the project.",
    )
    project.add_argument(
        "--project",
        metavar="DIR",
        help="KiCad project folder (default: search upward from the current folder)",
    )
    project.add_argument(
        "--global",
        dest="global_mode",
        action="store_true",
        help="Ignore any project; use the global ~/Documents/Kicad/easyeda2kicad lib",
    )
    project.add_argument("--sym-lib", dest="sym_lib", help="Symbol library file")
    project.add_argument("--fp-lib", dest="fp_lib", help="Footprint library folder")
    project.add_argument("--model-dir", dest="model_dir", help="3D model folder")
    project.add_argument(
        "--config", metavar="PATH", help="Extra TOML config file (highest priority)"
    )
    project.add_argument(
        "--no-register",
        dest="no_register",
        action="store_true",
        help="Don't add the libraries to the project's sym-lib-table / fp-lib-table",
    )

    return parser


def _resolve_project(arguments: dict[str, Any]) -> Path | None:
    if arguments["global_mode"] or arguments["output"]:
        return None
    if arguments["project"]:
        project_dir = Path(arguments["project"]).expanduser().resolve()
        if not project_dir.is_dir():
            raise ValueError(f"Project folder not found: {project_dir}")
        if not any(project_dir.glob("*.kicad_pro")):
            logging.warning(f"No .kicad_pro file in {project_dir}")
        return project_dir
    return find_project(Path.cwd())


def _with_suffix(path_str: str, suffix: str) -> str:
    return path_str if path_str.endswith(suffix) else path_str + suffix


def _setup_project_paths(
    arguments: dict[str, Any], project_dir: Path, library: dict[str, Any]
) -> None:
    sym_lib = project_dir / _with_suffix(
        arguments["sym_lib"] or library["sym_lib"], ".kicad_sym"
    )
    fp_lib = project_dir / _with_suffix(
        arguments["fp_lib"] or library["fp_lib"], ".pretty"
    )
    model_dir = project_dir / (arguments["model_dir"] or library["model_dir"])
    svg_dir = project_dir / library["svg_dir"]

    for folder in (sym_lib.parent, fp_lib.parent, model_dir.parent):
        folder.mkdir(parents=True, exist_ok=True)

    arguments.update(
        project_dir=project_dir,
        sym_lib_path=sym_lib,
        sym_lib_name=sym_lib.stem,
        fp_lib_dir=fp_lib,
        fp_lib_name=fp_lib.stem,
        model_dir_path=model_dir,
        model_3d_ref=kiprjmod_uri(project_dir, model_dir),
        svg_dir=svg_dir,
        register_tables=bool(library.get("register_tables", True))
        and not arguments["no_register"],
    )


def _setup_output_paths(arguments: dict[str, Any]) -> None:
    """Upstream layout: everything derived from one --output base."""
    output = arguments["output"]
    if arguments.get("use_default_folder"):
        model_3d_ref = "${EASYEDA2KICAD}/easyeda2kicad.3dshapes"
    elif arguments["project_relative"]:
        model_3d_ref = (
            "${KIPRJMOD}/"
            + Path(f"{output}.3dshapes").relative_to(Path.cwd()).as_posix()
        )
    else:
        model_3d_ref = Path(f"{output}.3dshapes").as_posix()
    arguments.update(
        project_dir=None,
        sym_lib_path=Path(f"{output}.kicad_sym"),
        fp_lib_dir=Path(f"{output}.pretty"),
        fp_lib_name=Path(output).stem,
        model_dir_path=Path(f"{output}.3dshapes"),
        model_3d_ref=model_3d_ref,
        svg_dir=Path(f"{output}.svgs"),
        register_tables=False,
    )


def valid_arguments(arguments: dict[str, Any]) -> bool:
    arguments["lcsc_id"] = list(arguments.get("lcsc_ids") or []) + list(
        arguments.get("lcsc_id") or []
    )
    if not arguments["lcsc_id"]:
        logging.error("No LCSC id given, e.g.  easyeda2kicad C2040")
        return False

    for key, default in (
        ("project", None),
        ("global_mode", False),
        ("sym_lib", None),
        ("fp_lib", None),
        ("model_dir", None),
        ("config", None),
        ("no_register", False),
    ):
        arguments.setdefault(key, default)

    try:
        project_dir = _resolve_project(arguments)
    except ValueError as err:
        logging.error(str(err))
        return False
    extra_config = (
        Path(arguments["config"]).expanduser() if arguments["config"] else None
    )
    settings = load_settings(project_dir, extra_config)
    file_defaults = settings["defaults"]
    for key in ("overwrite", "use_cache"):
        if arguments.get(key) is None:
            arguments[key] = bool(file_defaults.get(key, False))

    for lcsc_id in arguments["lcsc_id"]:
        if not lcsc_id.startswith("C"):
            logging.error(f"lcsc_id '{lcsc_id}' should start with C")
            return False

    if arguments["full"]:
        arguments["symbol"], arguments["footprint"], arguments["3d"] = True, True, True

    if not any(
        [arguments["symbol"], arguments["footprint"], arguments["3d"], arguments["svg"]]
    ) and file_defaults.get("full", False):
        arguments["symbol"], arguments["footprint"], arguments["3d"] = True, True, True

    if not any(
        [arguments["symbol"], arguments["footprint"], arguments["3d"], arguments["svg"]]
    ):
        logging.error(
            "Missing action arguments\n"
            "  easyeda2kicad --lcsc_id=C2040 --footprint\n"
            "  easyeda2kicad --lcsc_id=C2040 --symbol\n"
            "  easyeda2kicad --lcsc_id=C2040 --svg"
        )
        return False

    try:
        cli_fields = parse_custom_fields(arguments["custom_field"])
    except ValueError as err:
        logging.error(str(err))
        return False
    arguments["custom_fields"] = {
        str(k): str(v) for k, v in settings.get("custom_fields", {}).items()
    }
    arguments["custom_fields"].update(cli_fields)

    if project_dir is not None:
        _setup_project_paths(arguments, project_dir, settings["library"])
        logging.info(f"Project mode: {project_dir}")
        return True

    if arguments["project_relative"] and not arguments["output"]:
        logging.error(
            "A project specific library path should be given with --output option when"
            " using --project-relative option\nFor example: easyeda2kicad"
            " --lcsc_id=C2040 --full"
            " --output=C:/Users/your_username/Documents/Kicad/6.0/projects/my_project"
            " --project-relative"
        )
        return False

    if arguments["output"]:
        output_path = Path(arguments["output"])

        # If the user passed a directory (no filename), use default lib name
        if output_path.is_dir():
            base_folder = output_path
            lib_name = "easyeda2kicad"
        else:
            base_folder = output_path.parent
            lib_name = output_path.stem or "easyeda2kicad"

        if not base_folder.is_dir():
            logging.error(f"Can't find the folder : {base_folder}")
            return False
    else:
        base_folder = Path.home() / "Documents" / "Kicad" / "easyeda2kicad"
        base_folder.mkdir(parents=True, exist_ok=True)
        lib_name = "easyeda2kicad"
        arguments["use_default_folder"] = True

    arguments["output"] = str(base_folder / lib_name)
    _setup_output_paths(arguments)

    return True


def _process_component(
    component_id: str,
    arguments: dict[str, Any],
    api: EasyedaApi,
) -> bool:
    """Process a single LCSC component. Returns True on success, False on error."""
    cad_data = api.get_cad_data_of_component(lcsc_id=component_id)
    if not cad_data:
        logging.error(f"Failed to fetch data from EasyEDA API for part {component_id}")
        return False

    if arguments["symbol"]:
        # ---------------- SYMBOL ----------------
        easyeda_symbol: EeSymbol = EasyedaSymbolImporter(
            easyeda_cp_cad_data=cad_data
        ).get_symbol()
        lib_path = str(arguments["sym_lib_path"])
        exporter = ExporterSymbolKicad(
            symbol=easyeda_symbol,
            lib_path=lib_path,
            custom_fields=arguments["custom_fields"],
        )
        if not exporter.save_to_lib(
            lib_path=lib_path,
            footprint_lib_name=arguments["fp_lib_name"],
            overwrite=arguments["overwrite"],
        ):
            logging.error(
                f"Symbol for {component_id} already exists. Use --overwrite to update"
            )
            return False
        if easyeda_symbol.sub_symbols:
            logging.info(
                f"Integrated {len(easyeda_symbol.sub_symbols)} sub-symbols into main symbol"
            )
        logging.info(
            f"Created Kicad symbol for ID : {component_id}\n"
            f"       Symbol name : {easyeda_symbol.info.name}\n"
            f"       Library path : {lib_path}"
        )

    if arguments["footprint"]:
        # ---------------- FOOTPRINT ----------------
        easyeda_footprint = EasyedaFootprintImporter(
            easyeda_cp_cad_data=cad_data
        ).get_footprint()
        footprint_path = Path(arguments["fp_lib_dir"])
        if (
            footprint_path / f"{easyeda_footprint.info.name}.kicad_mod"
        ).is_file() and not arguments["overwrite"]:
            logging.error(
                f"Footprint for {component_id} already exists. Use --overwrite to replace"
            )
            return False
        model_3d_path = arguments["model_3d_ref"]
        footprint_filename = f"{easyeda_footprint.info.name}.kicad_mod"
        ExporterFootprintKicad(footprint=easyeda_footprint).export(
            footprint_full_path=str(footprint_path / footprint_filename),
            model_3d_path=model_3d_path,
        )
        logging.info(
            f"Created Kicad footprint for ID: {component_id}\n"
            f"       Footprint name: {easyeda_footprint.info.name}\n"
            f"       Footprint path: {footprint_path / footprint_filename}"
        )

    if arguments["svg"]:
        # ---------------- SVG ----------------
        svg_dir = Path(arguments["svg_dir"])
        svg_dir.mkdir(parents=True, exist_ok=True)

        sym_svg_path = svg_dir / f"{component_id}_symbol.svg"
        sym_svg = render_symbol_svg(cad_data)
        sym_svg_path.write_text(sym_svg, encoding="utf-8")
        logging.info(
            f"Created SVG symbol for ID: {component_id}\n       Path: {sym_svg_path}"
        )

        fp_svg_path = svg_dir / f"{component_id}_footprint.svg"
        fp_svg = render_footprint_svg(cad_data)
        fp_svg_path.write_text(fp_svg, encoding="utf-8")
        logging.info(
            f"Created SVG footprint for ID: {component_id}\n       Path: {fp_svg_path}"
        )

    if arguments["3d"]:
        # ---------------- 3D MODEL ----------------
        model_exporter = Exporter3dModelKicad(
            model_3d=Easyeda3dModelImporter(
                easyeda_cp_cad_data=cad_data,
                download_raw_3d_model=True,
                api=api,
            ).output,
        )
        output_dir = Path(arguments["model_dir_path"])
        if not model_exporter.output:
            logging.warning(f"No 3D model available for ID: {component_id}")
        elif not model_exporter.export(
            output_dir=str(output_dir), overwrite=arguments["overwrite"]
        ):
            logging.error(
                f"3D model for {component_id} already exists. Use --overwrite to replace"
            )
            return False
        else:
            model_name = model_exporter.output.name
            logging.info(
                f"Created 3D model for ID: {component_id}\n"
                f"       3D model name: {model_name}\n"
                f"       3D model path (wrl): {output_dir / f'{model_name}.wrl'}\n"
                f"       3D model path (step): {output_dir / f'{model_name}.step'}"
            )

    return True


def main(argv: list[str] = sys.argv[1:]) -> int:
    print(f"-- easyeda2kicad.py v{__version__} --")

    # cli interface
    parser = get_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as err:
        return err.code if isinstance(err.code, int) else 1
    arguments = vars(args)

    log_level = logging.DEBUG if arguments["debug"] else logging.INFO
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    if not root_logger.handlers:
        handler = logging.StreamHandler()
        handler.setLevel(log_level)
        handler.setFormatter(
            logging.Formatter(fmt="[{levelname}] {message}", style="{")
        )
        root_logger.addHandler(handler)

    if not valid_arguments(arguments=arguments):
        return 1

    api = EasyedaApi(use_cache=arguments["use_cache"])
    had_errors = False

    for component_id in arguments["lcsc_id"]:
        if not _process_component(component_id, arguments, api):
            had_errors = True

    if arguments.get("register_tables"):
        _register_project_libs(arguments)

    return 1 if had_errors else 0


def _register_project_libs(arguments: dict[str, Any]) -> None:
    project_dir: Path = arguments["project_dir"]
    changed = False
    sym_lib: Path = arguments["sym_lib_path"]
    fp_lib: Path = arguments["fp_lib_dir"]
    if sym_lib.is_file():
        changed |= ensure_lib_table_entry(
            project_dir / SYM_TABLE,
            arguments["sym_lib_name"],
            kiprjmod_uri(project_dir, sym_lib),
        )
    if fp_lib.is_dir():
        changed |= ensure_lib_table_entry(
            project_dir / FP_TABLE,
            arguments["fp_lib_name"],
            kiprjmod_uri(project_dir, fp_lib),
        )
    if changed:
        logging.info(
            "Registered libraries in the project's library tables."
            " Reopen the project in KiCad to load them."
        )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
