#!/usr/bin/env python3
"""bethkit ESP 字符串工作流（所有 ESP 汉化构建脚本共用的唯一实现）。

流程：
  1. ``extract_units(plugins)``：直接用 bethkit 解析插件，导出原文单元
     （不需要 xEdit、masters、staging 或 load order）。
  2. 译文库：translations.zh.json =
     ``{"values": {原文: 译文}, "overrides": {插件: {原文: 译文}}}``。
  3. ``write_translated_plugin()``：打开原插件写回译文并 ``save_bundle``，
     回读校验所有字符串与插件头（flags / masters）。

约定：
  - 只处理非本地化插件（``is_localized=False``）；本地化插件（外部 .strings 表）报错。
  - 跳过空字符串；``HDPT`` / ``CLAS`` 不翻（VMAD 不在 bethkit 的文本枚举内）。
  - 原文保留原始尾部空白（尾部空格可能有语义）；查译文先精确匹配，
    再回退 ``rstrip()`` 以兼容旧 xEdit 导出去掉尾部空格的 units。
  - bethkit 对内联字符串按 Windows-1252 解码，写入中文必须显式
    ``inline_encoding="utf-8"``（对齐旧流程的 ``-cp-trans:utf-8``）。
  - units 键 ``插件|记录|ident|字段|n``：``INFO`` 的 ident 用 FormID，其余用 EDID；
    ``n`` 为同基出现序号（0 起）。
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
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


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dump_json(path: Path, data) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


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


def extract_units(plugins: dict[str, Path]) -> tuple[list[dict], int]:
    """导出插件原文单元；返回 ``(units, total)``。

    ``total`` 为所有非空字符串数（含 HDPT/CLAS 等不翻记录）。
    """
    units: list[dict] = []
    counters: dict[str, int] = {}
    total = 0
    for plugin_name, raw_path in plugins.items():
        path = Path(raw_path)
        if not path.is_file():
            raise SystemExit(f"目标插件缺失 {path}")
        with _open_plugin(path) as (plugin, context):
            if plugin.is_localized:
                raise SystemExit(f"本地化插件（外部字符串表）不支持：{plugin_name}")
            for ref, rec, edid, field, source, ignored in _iter_plugin_strings(
                plugin, context
            ):
                total += 1
                if ignored:
                    continue
                ident = f"{ref.identity.form_id:08X}" if rec == "INFO" else edid
                base = f"{plugin_name}|{rec}|{ident}|{field}"
                n = counters.get(base, 0)
                counters[base] = n + 1
                units.append(
                    {
                        "key": f"{base}|{n}",
                        "plugin": plugin_name,
                        "rec": rec,
                        "edid": edid,
                        "field": field,
                        "source": source,
                    }
                )
    return units, total


def _lookup_translation(plugin: str, source: str, translations: dict) -> str | None:
    """按插件 override → values 取译文；空/纯空白视为未译（回读会跳过空串）。"""
    overrides = translations.get("overrides", {}).get(plugin, {})
    keys = (source, source.rstrip())
    for key in keys:
        if key in overrides:
            value = overrides[key]
            if isinstance(value, str) and value.strip():
                return value
    values = translations.get("values", {})
    for key in keys:
        if key in values:
            value = values[key]
            if isinstance(value, str) and value.strip():
                return value
    return None


def resolve_translation(unit: dict, translations: dict) -> str | None:
    return _lookup_translation(unit["plugin"], unit["source"], translations)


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
    units: list[dict],
    translations: dict,
) -> dict:
    """写回译文到 ``out_dir/plugin_name``，保存并回读校验。

    校验项：units.json 的原文集合与当前插件一致（防上游漂移）、所有译文存在、
    输出插件回读后每条字符串等于预期译文（未翻记录保持原样）、插件头未变。
    """
    src = Path(src)
    if not src.is_file():
        raise SystemExit(f"目标插件缺失 {src}")

    expected = [unit for unit in units if unit["plugin"] == plugin_name]
    # 旧 xEdit units 去掉过尾部空白；比较时按 rstrip 对齐，实际写回仍用原样 source。
    expected_sources = Counter(unit["source"].rstrip() for unit in expected)
    missing_units = [
        unit["key"]
        for unit in expected
        if resolve_translation(unit, translations) is None
    ]
    if missing_units:
        raise SystemExit(
            f"{plugin_name}: 缺少 {len(missing_units)} 条译文，示例：{missing_units[:5]}"
        )

    output_dir = Path(out_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    with _open_plugin(src) as (plugin, context):
        if plugin.is_localized:
            raise SystemExit(f"本地化插件（外部字符串表）不支持：{plugin_name}")
        with LocalizationEditor(plugin, context) as editor:
            entries = list(_iter_plugin_strings(plugin, context))
            actual_counter = Counter(
                source.rstrip()
                for _ref, _rec, _edid, _field, source, ignored in entries
                if not ignored
            )
            if actual_counter != expected_sources:
                added = list((actual_counter - expected_sources).elements())
                removed = list((expected_sources - actual_counter).elements())
                raise SystemExit(
                    f"{plugin_name}: units.json 与上游插件原文不一致"
                    f"（新增 {len(added)} 条 / 消失 {len(removed)} 条），"
                    f"先重导 units.json；示例：{added[:3]} / {removed[:3]}"
                )

            expected_outputs: list[tuple[str, bool, str, str]] = []
            missing: list[str] = []
            for ref, rec, _edid, field, source, ignored in entries:
                if ignored:
                    expected_outputs.append((ref.text, False, rec, field))
                    continue
                translation = _lookup_translation(plugin_name, source, translations)
                if translation is None:
                    missing.append(source)
                    expected_outputs.append(("", False, rec, field))
                    continue
                if translation != ref.text:
                    editor.replace(ref, translation, inline_encoding="utf-8")
                expected_outputs.append((translation, True, rec, field))

            if missing:
                raise SystemExit(
                    f"{plugin_name}: 缺少 {len(missing)} 条译文，示例：{missing[:5]}"
                )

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
