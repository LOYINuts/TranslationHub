#!/usr/bin/env python3
"""Export a module's ``translations.dsd.json`` as DSD-native JSON files.

DSD (Dynamic String Distributor) reads ``SKSE/Plugins/DynamicStringDistributor/
<Plugin>/<file>.json`` at startup and replaces strings at runtime. Our store uses
the same seven fields as DSD/SSE-AT's export format (``original, string, status,
form_id, type, index, editor_id``), but our ``index`` is an internal occurrence
ordinal. DSD instead expects a record-specific index for the repeated-string
types (``INFO`` / ``QUST`` / ``PERK`` / ``MESG``).

The index derivation here is ported from SSE Auto Translator's
``core/file_types/plugin/string_indexes.py`` (also bethkit-based), so the output
matches what DSD expects:

* ``INFO NAM1``  -> ``TRDT`` response number (byte 12)
* ``QUST NNAM``  -> ``QOBJ`` objective index (first 2 bytes, signed)
* ``QUST CNAM``  -> stable blake2b hash of stage + sorted conditions + occurrence
  (DSD matches these by ``original`` text via its legacy path, so the hash only
  needs to be unique within the record)
* ``MESG ITXT``  -> menu-button list position (0-based)
* ``PERK EPF2``  -> ``EPF3`` fragment index; ``PERK EPFD`` -> EPFD counter

Usage::

    uv run export_dsd.py other_translation/missives
    uv run export_dsd.py missives-worldspace -o dist/dsd
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from config import repo_root, setup_cli_logging
from esp_io import (
    DSD_FILENAME,
    _iter_plugin_strings,
    _open_plugin,
    dump_json,
    find_seven_zip,
    load_dsd,
    load_json,
)

log = logging.getLogger(__name__)
ROOT = Path(repo_root())
OUTPUT_SUBDIR = Path("SKSE") / "Plugins" / "DynamicStringDistributor"
DSD_FILENAME_OUT = "zh_CN.json"


class StringIndexes:
    """Derive DSD's text-independent indexes for repeated plugin strings.

    Ported from SSE Auto Translator (bethkit-based). Response, objective, perk and
    message indexes keep their historical meaning; quest journal (``QUST CNAM``)
    indexes are hashes of stage + conditions + occurrence so reordering is harmless.
    """

    INDEXED_SIGNATURES = frozenset({b"INFO", b"QUST", b"PERK", b"MESG"})

    def __init__(self) -> None:
        self.__form_id: int | None = None
        self.__indexes: dict[int, int] = {}

    def get(self, record, subrecord_index: int) -> int | None:
        form_id = int(record.form_id)
        if self.__form_id != form_id:
            signature = bytes(record.signature)
            self.__indexes = (
                self.__scan(record, signature)
                if signature in self.INDEXED_SIGNATURES
                else {}
            )
            self.__form_id = form_id
        return self.__indexes.get(subrecord_index)

    @staticmethod
    def __scan(record, record_signature: bytes) -> dict[int, int]:
        indexes: dict[int, int] = {}
        response = 0
        objective = 0
        message = 0
        perk_type: int | None = None
        perk_text = 0
        pending_button: int | None = None
        stage = b""
        conditions: list[bytes] = []
        occurrences: dict[bytes, int] = {}

        for position, signature in enumerate(record.subrecord_signatures()):
            signature = bytes(signature)
            match record_signature:
                case b"INFO":
                    if signature == b"TRDT":
                        response = int.from_bytes(
                            record.subrecord_at(position).raw_bytes[12:13], "little"
                        )
                    elif signature == b"NAM1":
                        indexes[position] = response

                case b"QUST":
                    if signature == b"INDX":
                        stage = record.subrecord_at(position).raw_bytes[:2]
                        conditions = []
                    elif signature == b"QSDT":
                        conditions = []
                    elif signature == b"CTDA":
                        conditions.append(record.subrecord_at(position).raw_bytes)
                    elif signature in (b"CIS1", b"CIS2") and conditions:
                        data = record.subrecord_at(position).raw_bytes
                        conditions[-1] += (
                            signature + len(data).to_bytes(4, "little") + data
                        )
                    elif signature == b"CNAM":
                        entry = stage + b"".join(
                            len(condition).to_bytes(4, "little") + condition
                            for condition in sorted(conditions)
                        )
                        occurrence = occurrences.get(entry, 0)
                        occurrences[entry] = occurrence + 1
                        indexes[position] = int.from_bytes(
                            hashlib.blake2b(
                                entry + occurrence.to_bytes(4, "little"),
                                digest_size=4,
                            ).digest(),
                            "big",
                        )
                    elif signature == b"QOBJ":
                        objective = int.from_bytes(
                            record.subrecord_at(position).raw_bytes[:2],
                            "little",
                            signed=True,
                        )
                    elif signature == b"NNAM":
                        indexes[position] = objective

                case b"PERK":
                    if pending_button is not None and signature == b"EPF3":
                        indexes[pending_button] = int.from_bytes(
                            record.subrecord_at(position).raw_bytes[2:], "little"
                        )
                    pending_button = None
                    if signature == b"EPFT":
                        perk_type = int.from_bytes(
                            record.subrecord_at(position).raw_bytes[:1], "little"
                        )
                    elif signature == b"EPFD":
                        indexes[position] = perk_text
                        if perk_type == 7:
                            perk_text += 1
                    elif signature == b"EPF2":
                        pending_button = position

                case _:
                    if signature == b"ITXT":
                        indexes[position] = message
                        message += 1

        return indexes


def scan_plugin(plugin_path: Path, plugin_name: str) -> list[dict]:
    """Enumerate a plugin's strings with both our ordinal and DSD's index."""
    rows: list[dict] = []
    with _open_plugin(plugin_path) as (plugin, context):
        indexer = StringIndexes()
        records: dict[int, object] = {}
        for ref, record_sig, editor_id, field, source, ignored in _iter_plugin_strings(
            plugin, context
        ):
            if ignored or not source.strip():
                continue
            form_id = int(ref.identity.form_id)
            record = records.get(form_id)
            if record is None:
                record = plugin.find_record(form_id)
                records[form_id] = record
            rows.append(
                {
                    "form_id": f"{form_id:08X}|{plugin_name}",
                    "type": f"{record_sig} {field}",
                    "editor_id": editor_id,
                    "original": source,
                    "dsd_index": indexer.get(record, ref.identity.subrecord_index),
                    "_fid": form_id,
                    "_field": field,
                }
            )

    counts = Counter((row["_fid"], row["_field"]) for row in rows)
    seen: Counter = Counter()
    for row in rows:
        base = (row["_fid"], row["_field"])
        occurrence = seen[base]
        seen[base] += 1
        row["index"] = None if counts[base] == 1 else occurrence
    return rows


def dsd_entries(rows: list[dict], store: dict[tuple, dict]) -> list[dict]:
    """Map our stored translations onto DSD-native entries (translated only)."""
    entries: list[dict] = []
    for row in rows:
        stored = store.get((row["form_id"], row["type"], row["index"]))
        if stored is None:
            continue
        text = stored.get("string") or ""
        if not text.strip() or text == stored.get("original"):
            continue
        entries.append(
            {
                "original": stored["original"],
                "string": text,
                "status": stored.get("status", "TranslationComplete"),
                "form_id": row["form_id"],
                "type": row["type"],
                "index": row["dsd_index"],
                "editor_id": stored.get("editor_id"),
            }
        )
    return entries


def resolve_sources(manifest: dict, tmp_dirs: list[Path]) -> dict[str, Path]:
    """Return plugin -> source plugin path (extracting the archive if needed)."""
    if manifest.get("archive"):
        seven = find_seven_zip()
        extracted = Path(tempfile.mkdtemp(prefix="dsd_export_src_"))
        tmp_dirs.append(extracted)
        subprocess.run(
            [seven, "x", str(manifest["archive"]), f"-o{extracted}", "-y"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return {
            plugin: extracted / folder / plugin
            for plugin, folder in manifest["plugins"].items()
        }
    return {plugin: Path(raw) for plugin, raw in manifest["plugins"].items()}


def resolve_module_dir(target: str) -> Path:
    path = Path(target)
    if path.is_dir():
        return path
    for root in ("other_translation", "dialogue_mod_translation"):
        candidate = ROOT / root / target
        if candidate.is_dir():
            return candidate
    raise SystemExit(f"找不到模组目录：{target}")


def export_module(module_dir: Path, output_root: Path) -> int:
    manifest = load_json(module_dir / "manifest.json")
    store_list = load_dsd(module_dir / DSD_FILENAME)
    store = {(e["form_id"], e["type"], e["index"]): e for e in store_list}

    tmp_dirs: list[Path] = []
    try:
        sources = resolve_sources(manifest, tmp_dirs)
        total = 0
        for plugin_name, plugin_path in sources.items():
            if not plugin_path.is_file():
                log.error("缺少插件源文件：%s", plugin_path)
                return 1
            rows = scan_plugin(plugin_path, plugin_name)
            entries = dsd_entries(rows, store)
            if not entries:
                log.warning("%s：无已翻译条目，跳过", plugin_name)
                continue
            folder = output_root / OUTPUT_SUBDIR / plugin_name
            folder.mkdir(parents=True, exist_ok=True)
            dump_json(folder / DSD_FILENAME_OUT, entries)
            log.info("%s：%d 条", plugin_name, len(entries))
            total += len(entries)
        log.info("合计导出 %d 条 → %s", total, output_root)
        return 0
    finally:
        for tmp in tmp_dirs:
            shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "module", help="模组目录或其名称（other_translation / dialogue）"
    )
    parser.add_argument("-o", "--output", help="输出根目录（默认 dist/dsd/<模组名>）")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args()

    setup_cli_logging(verbose=args.verbose)
    module_dir = resolve_module_dir(args.module)
    output_root = (
        Path(args.output) if args.output else ROOT / "dist" / "dsd" / module_dir.name
    )
    return export_module(module_dir, output_root)


if __name__ == "__main__":
    sys.exit(main())
