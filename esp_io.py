#!/usr/bin/env python3
"""bethkit ESP 字符串工作流（所有 ESP 汉化构建脚本共用的唯一实现）。

译文库采用 DSD 导出格式（``translations.dsd.json``，JSON 数组）：

  {
    "original": "英文原文",
    "string": "中文译文",
    "status": "TranslationRequired" | "TranslationComplete",
    "form_id": "00045457|FDE Camilla.esp",
    "type": "INFO NAM1",
    "index": 0 | null,
    "editor_id": "..."
  }

``index`` 对齐 DSD：``QUST NNAM`` / ``MESG ITXT`` / ``PERK EPF2`` / ``PERK EPFD`` /
``INFO NAM1`` 取记录内派生值（目标编号 / 按钮序号 / 响应号等），其余类型沿用出现序号
（单值 ``null``，重复从 0 起；DSD 本就会忽略这些 index）。``(form_id, type, index)``
唯一确定一条字符串，因此译文库本身就是 DSD 可直接读取的格式。``status`` 只按译文是否
为空推导，不参与构建判断；空串/纯空白视为未译。``HDPT`` / ``CLAS`` 不翻。

构建时实时枚举插件原文，不再维护 ``units.json`` / ``pending.json`` 快照。
上游原文变化用 ``--changed`` 核对、``--accept-source`` 接受；新条目用 ``--sync``
补空译文。所有写回都显式 ``inline_encoding="utf-8"``（插件内联串默认按
Windows-1252 解码）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import struct
import subprocess
import tempfile
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from bethkit import (
    Game,
    LocalizationEditor,
    Plugin,
    SchemaCatalog,
    SemanticContext,
)

GAME = Game.SKYRIM_SE
IGNORED_RECORDS = frozenset({"HDPT", "CLAS"})
"""不翻的记录类型（VMAD 不会出现在 bethkit 的文本枚举里）。"""

DSD_FILENAME = "translations.dsd.json"
DSD_REQUIRED = "TranslationRequired"
DSD_COMPLETE = "TranslationComplete"
DSD_FIELD_ORDER = (
    "original",
    "string",
    "status",
    "form_id",
    "type",
    "index",
    "editor_id",
)

DSD_INDEX_TYPES = frozenset(
    {"QUST NNAM", "MESG ITXT", "PERK EPF2", "PERK EPFD", "INFO NAM1"}
)
"""DSD 运行时按 ``index`` 取串的类型。

这些类型 index 必须是记录内派生值（目标编号 / 按钮序号 / 响应号），否则 DSD 会串位或
跳过。``QUST CNAM`` 虽也要求 index，但 DSD 在带 ``original`` 时按原文匹配、忽略 index，
故仍沿用出现序号（更稳定，不易因条件变化抖动）。其余类型 DSD 会把 index 强制清空。
"""


class StringIndexes:
    """计算 DSD 需要的记录内索引（从 SSE Auto Translator 移植，bethkit 实现）。

    目标编号、响应号、按钮/条件片段序号沿用历史含义；任务日志 ``QUST CNAM`` 用
    stage+条件+出现次数的 blake2b 哈希，重排也稳定。返回 ``None`` 表示该子记录
    不需要索引（对应类型 DSD 会忽略 index）。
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


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump_json(path: Path, data) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def dump_dsd(path: Path, entries: list[dict]) -> None:
    """写 DSD 译文库，字段按 DSD 标准顺序输出。"""
    ordered = [{field: entry[field] for field in DSD_FIELD_ORDER} for entry in entries]
    dump_json(path, ordered)


def find_seven_zip(required: bool = True) -> str | None:
    for cand in (os.environ.get("SEVEN_ZIP"), shutil.which("7z"), shutil.which("7za")):
        if cand and Path(cand).exists():
            return cand
    for cand in (
        r"D:/Scoop/Global/shims/7z.exe",
        r"C:/Program Files/7-Zip/7z.exe",
        r"C:/Program Files (x86)/7-Zip/7z.exe",
    ):
        if Path(cand).exists():
            return cand
    if required:
        raise SystemExit("找不到 7z；设置 SEVEN_ZIP 环境变量")
    return None


def pack_7z(seven: str, source: Path, archive: Path, *names: str) -> None:
    """把 source 目录压成 7z；先写临时文件再 ``os.replace``，失败不毁旧包。"""
    source = Path(source)
    archive = Path(archive)
    archive.parent.mkdir(parents=True, exist_ok=True)
    tmp = archive.with_name(f"{archive.stem}.tmp{archive.suffix}")
    tmp.unlink(missing_ok=True)
    try:
        subprocess.run(
            [seven, "a", "-t7z", str(tmp), *(names or ("*",))],
            cwd=source,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        os.replace(tmp, archive)
    finally:
        tmp.unlink(missing_ok=True)


def publish_dir(stage: Path, dest: Path) -> None:
    """用已就绪的 stage 替换 dest；旧 dest 只在 stage 构建完成后才删除。"""
    stage = Path(stage)
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(stage), str(dest))


def read_plugin_header(path: Path) -> tuple[int, list[str]]:
    b = path.read_bytes()
    size = struct.unpack_from("<I", b, 4)[0]
    flags = struct.unpack_from("<I", b, 8)[0]
    pos, end = 24, 24 + size
    masters: list[str] = []
    while pos + 6 <= end:
        sig = b[pos : pos + 4]
        sz = struct.unpack_from("<H", b, pos + 4)[0]
        data = b[pos + 6 : pos + 6 + sz]
        if sig == b"MAST":
            masters.append(data.rstrip(b"\x00").decode("utf-8", "replace"))
        pos += 6 + sz
    return flags, masters


def check_plugin_header(plugin: str, orig: Path, new: Path) -> None:
    """输出插件必须保留原插件的 flags 与 master 列表。"""
    if read_plugin_header(orig) != read_plugin_header(new):
        raise SystemExit(f"{plugin} 头部标记或主文件列表发生变化")


@contextmanager
def _open_plugin(path: Path):
    """打开插件并建语义/编码上下文；cpoverride 存在时按 SSE-AT 约定生效。"""
    override = path.with_suffix(".cpoverride")
    with (
        Plugin.open(path, GAME) as plugin,
        SchemaCatalog.embedded() as catalog,
        catalog.package(GAME) as package,
        SemanticContext.for_plugin(
            package,
            plugin,
            cpoverride=override if override.is_file() else None,
            mixed=True,
        ) as context,
    ):
        yield plugin, context


def _iter_plugin_strings(plugin, context) -> Iterator[tuple]:
    """枚举非空文本：yield ``(reference, rec, edid, field, source, ignored)``。

    ``source`` 保留原始尾部空白；记录元数据按记录缓存。
    """
    record = None
    record_form_id = None
    rec = ""
    field_sigs: tuple[str, ...] = ()
    edid = ""
    edid_loaded = False

    for ref in plugin.iter_strings(context, preserve_opaque_nontext=True):
        text = ref.text
        if ref.string_id is not None:
            text = str(ref.string_id)
        if text is None or not text.strip():
            continue

        identity = ref.identity
        if identity.form_id != record_form_id:
            record = plugin.find_record(identity.form_id)
            record_form_id = identity.form_id
            rec = bytes(record.signature).decode("ascii")
            field_sigs = tuple(
                bytes(sig).decode("ascii") for sig in record.subrecord_signatures()
            )
            edid = ""
            edid_loaded = False

        field = field_sigs[identity.subrecord_index]
        ignored = rec in IGNORED_RECORDS
        if not ignored and not edid_loaded:
            edid = record.editor_id or ""
            edid_loaded = True
        yield ref, rec, edid, field, text, ignored


def _record_rows(plugin, context, plugin_name: str) -> list[dict]:
    """枚举插件全部非空字符串，并算出 DSD 的 ``type`` / ``index``。

    ``type`` 为 ``"记录 字段"``。``index`` 对齐 DSD：``DSD_INDEX_TYPES`` 里的类型取
    记录内派生值（目标编号 / 按钮序号 / 响应号，经 :class:`StringIndexes` 计算），
    其余类型 DSD 会清空 index，故沿用出现序号（单值 ``None``，重复从 0 起）以保证
    ``(form_id, type, index)`` 唯一、可回写。
    """
    rows: list[dict] = []
    for ref, rec, edid, field, source, ignored in _iter_plugin_strings(plugin, context):
        rows.append(
            {
                "ref": ref,
                "rec": rec,
                "field": field,
                "edid": edid,
                "source": source,
                "ignored": ignored,
                "form_id": ref.identity.form_id,
            }
        )

    counts = Counter(
        (row["form_id"], row["field"]) for row in rows if not row["ignored"]
    )
    seen: Counter = Counter()
    indexer = StringIndexes()
    record_cache: dict[int, object] = {}
    for row in rows:
        if row["ignored"]:
            continue
        base = (row["form_id"], row["field"])
        n = seen[base]
        seen[base] += 1
        row["type"] = f"{row['rec']} {row['field']}"
        row["form_id_text"] = f"{row['form_id']:08X}|{plugin_name}"
        if row["type"] in DSD_INDEX_TYPES:
            record = record_cache.get(row["form_id"])
            if record is None:
                record = plugin.find_record(row["form_id"])
                record_cache[row["form_id"]] = record
            row["index"] = indexer.get(record, row["ref"].identity.subrecord_index)
        else:
            row["index"] = None if counts[base] == 1 else n
    return rows


def _public_entry(row: dict) -> dict:
    return {
        "original": row["source"],
        "string": "",
        "status": DSD_REQUIRED,
        "form_id": row["form_id_text"],
        "type": row["type"],
        "index": row["index"],
        "editor_id": row["edid"],
    }


def dsd_key(entry: dict) -> tuple[str, str, int | None]:
    return entry["form_id"], entry["type"], entry["index"]


def dsd_plugin(entry: dict) -> str:
    return entry["form_id"].rsplit("|", 1)[1]


def format_dsd_key(key: tuple[str, str, int | None]) -> str:
    form_id, type_, index = key
    return f"{form_id} {type_} index={index}"


def is_translated(entry: dict) -> bool:
    value = entry.get("string")
    return isinstance(value, str) and bool(value.strip())


def entry_status(entry: dict) -> str:
    return DSD_COMPLETE if is_translated(entry) else DSD_REQUIRED


def extract_dsd_entries(plugins: dict[str, Path]) -> list[dict]:
    """实时枚举插件，返回 DSD 条目骨架（``string`` 为空）。"""
    entries: list[dict] = []
    for plugin_name, raw_path in plugins.items():
        path = Path(raw_path)
        if not path.is_file():
            raise SystemExit(f"目标插件缺失 {path}")
        with _open_plugin(path) as (plugin, context):
            if plugin.is_localized:
                raise SystemExit(f"本地化插件（外部字符串表）不支持：{plugin_name}")
            rows = _record_rows(plugin, context, plugin_name)
            entries.extend(_public_entry(row) for row in rows if not row["ignored"])

    keys = [dsd_key(entry) for entry in entries]
    if len(set(keys)) != len(keys):
        dupes = [key for key, n in Counter(keys).items() if n > 1]
        raise SystemExit(f"DSD 键重复：{format_dsd_key(dupes[0])}")
    return entries


def load_dsd(path: Path, missing_ok: bool = False) -> list[dict]:
    path = Path(path)
    if not path.exists():
        if missing_ok:
            return []
        raise SystemExit(f"缺少译文库 {path}")
    data = load_json(path)
    if not isinstance(data, list):
        raise SystemExit(f"{path} 必须是 DSD 导出格式的 JSON 数组")

    seen: set[tuple[str, str, int | None]] = set()
    for i, entry in enumerate(data):
        where = f"{path} 第 {i + 1} 条"
        if not isinstance(entry, dict):
            raise SystemExit(f"{where} 不是对象")
        for field in ("original", "string", "form_id", "type"):
            if not isinstance(entry.get(field), str):
                raise SystemExit(f"{where} 缺少字符串字段 {field}")
        if "|" not in entry["form_id"]:
            raise SystemExit(f"{where} form_id 必须是 'FormID|插件名'")
        if not entry["type"].strip():
            raise SystemExit(f"{where} type 不能为空")
        index = entry.get("index")
        if index is not None and (
            isinstance(index, bool) or not isinstance(index, int)
        ):
            raise SystemExit(f"{where} index 必须是整数或 null")
        if isinstance(index, int) and index < 0:
            raise SystemExit(f"{where} index 不能为负数")
        entry.setdefault("index", None)
        editor_id = entry.get("editor_id")
        if editor_id is None:
            entry["editor_id"] = ""
        elif not isinstance(editor_id, str):
            raise SystemExit(f"{where} editor_id 必须是字符串")
        status = entry.get("status")
        if status is not None and not isinstance(status, str):
            raise SystemExit(f"{where} status 必须是字符串")
        entry.setdefault("status", entry_status(entry))
        key = dsd_key(entry)
        if key in seen:
            raise SystemExit(f"{where} 重复键 {format_dsd_key(key)}")
        seen.add(key)
    return data


def dsd_report(live: list[dict], stored: list[dict]) -> dict:
    """对比实时原文与译文库，返回缺条目/原文变更/多余条目/空译文。"""
    live_map = {dsd_key(entry): entry for entry in live}
    stored_map = {dsd_key(entry): entry for entry in stored}
    missing = [key for key in live_map if key not in stored_map]
    extra = [key for key in stored_map if key not in live_map]
    changed = [
        key
        for key in live_map
        if key in stored_map
        and stored_map[key]["original"] != live_map[key]["original"]
    ]
    untranslated = [
        key
        for key in live_map
        if key in stored_map and not is_translated(stored_map[key])
    ]
    equal = [
        key
        for key in live_map
        if key in stored_map
        and is_translated(stored_map[key])
        and stored_map[key]["string"].strip() == live_map[key]["original"].strip()
    ]
    return {
        "missing": missing,
        "extra": extra,
        "changed": changed,
        "untranslated": untranslated,
        "equal": equal,
        "live_map": live_map,
        "stored_map": stored_map,
    }


def sync_dsd(stored: list[dict], live: list[dict]) -> tuple[list[dict], list]:
    """把实时原文里的新条目补进译文库（空译文），保留已有条目。"""
    stored_map = {dsd_key(entry): entry for entry in stored}
    result = list(stored)
    added: list[tuple[str, str, int | None]] = []
    for entry in live:
        key = dsd_key(entry)
        if key in stored_map:
            continue
        new_entry = dict(entry)
        new_entry["string"] = ""
        new_entry["status"] = DSD_REQUIRED
        result.append(new_entry)
        added.append(key)
    for entry in result:
        entry["status"] = entry_status(entry)
    return result, added


def accept_source_dsd(stored: list[dict], live: list[dict]) -> tuple[list[dict], list]:
    """接受上游原文变更：更新 ``original`` / ``editor_id``，保留译文。"""
    live_map = {dsd_key(entry): entry for entry in live}
    changed: list[tuple[str, str, int | None]] = []
    for entry in stored:
        key = dsd_key(entry)
        entry["status"] = entry_status(entry)
        live_entry = live_map.get(key)
        if live_entry is None:
            continue
        if entry["original"] != live_entry["original"]:
            entry["original"] = live_entry["original"]
            changed.append(key)
        entry["editor_id"] = live_entry.get("editor_id", "")
    return stored, changed


def extract_archive_entries(
    archive: Path, plugin_folders: dict[str, str]
) -> list[dict]:
    """解压上游 7z 后枚举 DSD 条目，供 FOMOD 构建脚本做检查/同步。"""
    seven = find_seven_zip()
    extracted = Path(tempfile.mkdtemp(prefix="esp_archive_"))
    try:
        subprocess.run(
            [seven, "x", str(archive), f"-o{extracted}", "-y"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        sources = {
            plugin: extracted / folder / plugin
            for plugin, folder in plugin_folders.items()
        }
        return extract_dsd_entries(sources)
    finally:
        shutil.rmtree(extracted, ignore_errors=True)


def dsd_check_command(
    live: list[dict], path: Path, logger: logging.Logger, label: str = ""
) -> int:
    prefix = f"{label}: " if label else ""
    path = Path(path)
    if not path.exists():
        logger.warning("%s译文库不存在 %s", prefix, path)
    stored = load_dsd(path, missing_ok=True)
    report = dsd_report(live, stored)
    logger.info(
        "%s原文 %d 条，缺条目 %d，原文变更 %d，多余条目 %d，空译文 %d",
        prefix,
        len(live),
        len(report["missing"]),
        len(report["changed"]),
        len(report["extra"]),
        len(report["untranslated"]),
    )
    for key in report["missing"][:5]:
        logger.warning("  缺条目 %s", format_dsd_key(key))
    for key in report["changed"][:5]:
        logger.warning("  原文变更 %s", format_dsd_key(key))
    for key in report["untranslated"][:5]:
        logger.warning("  空译文 %s", format_dsd_key(key))
    for key in report["extra"][:5]:
        logger.warning("  多余条目 %s", format_dsd_key(key))
    if report["equal"]:
        logger.warning(
            "%s%d 条译文与原文相同（保留英文时忽略）", prefix, len(report["equal"])
        )
    if not (
        report["missing"]
        or report["changed"]
        or report["untranslated"]
        or report["extra"]
    ):
        logger.info("%s[OK] 译文库与插件一致", prefix)
    return (
        1 if (report["missing"] or report["changed"] or report["untranslated"]) else 0
    )


def dsd_changed_command(
    live: list[dict], path: Path, logger: logging.Logger, label: str = ""
) -> int:
    prefix = f"{label}: " if label else ""
    stored = load_dsd(path, missing_ok=True)
    report = dsd_report(live, stored)
    if not report["changed"]:
        logger.info("%s无原文变更", prefix)
        return 0
    logger.info("%s%d 条原文变更：", prefix, len(report["changed"]))
    for key in report["changed"]:
        old = report["stored_map"][key]["original"]
        new = report["live_map"][key]["original"]
        logger.info(
            "%s%s\n  旧原文: %s\n  新原文: %s", prefix, format_dsd_key(key), old, new
        )
    return 0


def dsd_sync_command(
    live: list[dict],
    path: Path,
    logger: logging.Logger,
    assume_yes: bool = False,
    label: str = "",
) -> int:
    prefix = f"{label}: " if label else ""
    stored = load_dsd(path, missing_ok=True)
    report = dsd_report(live, stored)
    if not report["missing"]:
        logger.info("%s无新增条目", prefix)
        return 0
    if not assume_yes:
        logger.error(
            "%s有 %d 条新条目，非交互环境无法确认，请加 --yes 写入",
            prefix,
            len(report["missing"]),
        )
        return 1
    entries, added = sync_dsd(stored, live)
    dump_dsd(path, entries)
    logger.info("%s已写入 %d 条新条目（空译文，待补译）", prefix, len(added))
    return 0


def dsd_accept_command(
    live: list[dict], path: Path, logger: logging.Logger, label: str = ""
) -> int:
    prefix = f"{label}: " if label else ""
    path = Path(path)
    if not path.exists():
        logger.error("%s缺少译文库 %s", prefix, path)
        return 1
    stored = load_dsd(path)
    report = dsd_report(live, stored)
    if not report["changed"]:
        logger.info("%s无原文变更", prefix)
        return 0
    entries, changed = accept_source_dsd(stored, live)
    dump_dsd(path, entries)
    logger.info("%s已接受 %d 条原文变更", prefix, len(changed))
    return 0


def check_import_result(result: dict, expected: int) -> None:
    """校验回读结果：所有译文命中且无 mismatch。"""
    if result.get("matched") == expected and result.get("mismatch") == 0:
        return
    mismatches = result.get("mismatches") or []
    detail = "".join(
        f"\n  回读不一致 {item.get('rec')} {item.get('field')} "
        f"expected={item.get('expected')!r} actual={item.get('actual')!r}"
        for item in mismatches[:10]
    )
    raise SystemExit(
        f"译文覆盖不完整：seen={result.get('seen')} "
        f"matched={result.get('matched')} mismatch={result.get('mismatch')} "
        f"expected={expected}{detail}"
    )


def write_translated_plugin(
    plugin_name: str,
    src: Path,
    out_dir: Path,
    entries: list[dict],
) -> dict:
    """按 DSD 译文库把译文写回 ``out_dir/plugin_name``，保存并回读校验。

    校验项：实时原文与译文库的 ``(form_id, type, index)`` 一致（防上游漂移）、
    所有译文非空、输出插件回读后每条字符串等于预期译文（未翻记录保持原样）、
    插件头未变。
    """
    src = Path(src)
    if not src.is_file():
        raise SystemExit(f"目标插件缺失 {src}")

    stored: dict[tuple[str, str, int | None], dict] = {}
    for entry in entries:
        if dsd_plugin(entry) != plugin_name:
            continue
        key = dsd_key(entry)
        if key in stored:
            raise SystemExit(f"{plugin_name}: 译文库重复键 {format_dsd_key(key)}")
        stored[key] = entry

    output_dir = Path(out_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    with _open_plugin(src) as (plugin, context):
        if plugin.is_localized:
            raise SystemExit(f"本地化插件（外部字符串表）不支持：{plugin_name}")
        rows = _record_rows(plugin, context, plugin_name)

        missing: list[tuple[str, str, int | None]] = []
        changed: list[tuple[str, str, int | None]] = []
        untranslated: list[tuple[str, str, int | None]] = []
        for row in rows:
            if row["ignored"]:
                continue
            key = (row["form_id_text"], row["type"], row["index"])
            entry = stored.get(key)
            if entry is None:
                missing.append(key)
            elif entry["original"] != row["source"]:
                changed.append(key)
            elif not is_translated(entry):
                untranslated.append(key)
        if missing or changed or untranslated:
            parts = []
            if missing:
                parts.append(f"缺条目 {len(missing)}（先 --sync --yes）")
            if changed:
                parts.append(
                    f"原文变更 {len(changed)}（先 --changed 核对，再 --accept-source）"
                )
            if untranslated:
                parts.append(f"空译文 {len(untranslated)}（先补译）")
            samples = " / ".join(
                format_dsd_key(key) for key in (missing + changed + untranslated)[:5]
            )
            raise SystemExit(
                f"{plugin_name}: " + "，".join(parts) + f"；示例：{samples}"
            )

        with LocalizationEditor(plugin, context) as editor:
            expected_outputs: list[tuple[str, bool, str, str]] = []
            for row in rows:
                if row["ignored"]:
                    expected_outputs.append(
                        (row["ref"].text, False, row["rec"], row["field"])
                    )
                    continue
                key = (row["form_id_text"], row["type"], row["index"])
                translation = stored[key]["string"]
                if translation != row["ref"].text:
                    editor.replace(row["ref"], translation, inline_encoding="utf-8")
                expected_outputs.append((translation, True, row["rec"], row["field"]))

            saved = editor.save_bundle(output_dir, plugin_name, exist_ok=True)

    saved_path = Path(saved) / plugin_name
    with _open_plugin(saved_path) as (plugin, context):
        output_texts = [
            ref.text for ref, *_rest in _iter_plugin_strings(plugin, context)
        ]

    mismatches = []
    matched = 0
    if len(output_texts) != len(expected_outputs):
        mismatches.append(
            {
                "rec": "",
                "field": "",
                "expected": f"{len(expected_outputs)} strings",
                "actual": f"{len(output_texts)} strings",
            }
        )
    else:
        for actual, (wanted, translatable, rec, field) in zip(
            output_texts, expected_outputs
        ):
            if actual == wanted:
                if translatable:
                    matched += 1
            else:
                mismatches.append(
                    {
                        "rec": rec,
                        "field": field,
                        "expected": wanted,
                        "actual": actual,
                    }
                )

    check_plugin_header(plugin_name, src, saved_path)
    return {
        "seen": len(output_texts),
        "matched": matched,
        "mismatch": len(mismatches),
        "mismatches": mismatches,
    }
