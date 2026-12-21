#!/usr/bin/env python3
"""Build the Vel'dun UI Chinese FOMOD from the three Nexus archives.

Repeatable workflow on every upstream update:
  1. Unpack the three archives found in ``archives_dir`` (regex from manifest).
  2. Extract every translatable unit: ``*_english/_ENGLISH.txt`` MCM files,
     ``CompareEquipmentNG_translation.ini`` ([Translations] only), and the
     *text* entries of the DSD perk json files. Pure icon-glyph DSD entries
     and config files are left untouched.
  3. Diff extracted English against the stored snapshot (``units.json``) to
     report new / changed / removed keys.
  4. ``--build`` renders the Chinese files and assembles the FOMOD.

Some components ship several *variant* files with the same filename (e.g.
Character Menu SE has Hand-to-Hand / 32x9 / Simonrim variants). They land on
the same Data path, so the translation must cover the union of their keys;
per-key English conflicts are reported for manual attention.

``manifest.json`` describes components; no mod list lives in this Python file.
Translations live in ``translations.zh.json`` (key -> Chinese). This custom
FOMOD project does not use the standard ``translations.json`` name, which
``check_all.py`` reserves for mods registered in ``mods.toml``. For non-icon DSD
files the FOMOD detects the original English file with
``fileDependency ... state="Active"``, which MO2 honours for non-plugin files.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from config import fomod_archive_path

HERE = Path(__file__).resolve().parent
PROJECT = HERE / "other_translation" / "veldun-ui"
MANIFEST = PROJECT / "manifest.json"
UNITS = PROJECT / "units.json"
TRANSLATIONS = PROJECT / "translations.zh.json"


# ── generic helpers ──────────────────────────────────────────────────────────


def load_json(path: Path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def find_seven_zip() -> str:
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
    raise SystemExit("找不到 7z；设置 SEVEN_ZIP 环境变量")


def decode(raw: bytes, encoding: str) -> str:
    if encoding == "utf-16-le-bom":
        return raw.decode("utf-16")
    if encoding == "utf-8-bom":
        return raw.decode("utf-8-sig")
    return raw.decode("utf-8")


def encode(text: str, encoding: str) -> bytes:
    if encoding == "utf-16-le-bom":
        return b"\xff\xfe" + text.encode("utf-16-le")
    if encoding == "utf-8-bom":
        return b"\xef\xbb\xbf" + text.encode("utf-8")
    return text.encode("utf-8")


def newline_of(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def extract(seven: str, archive: str, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [seven, "x", archive, f"-o{dest}", "-y"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def discover_archives(manifest: dict) -> dict[str, str]:
    root = Path(manifest["archives_dir"])
    files = [p for p in root.iterdir() if p.is_file() and p.suffix.lower() == ".7z"]
    found: dict[str, str] = {}
    for name, pattern in manifest["archive_patterns"].items():
        rx = re.compile(pattern, re.IGNORECASE)
        hits = [p for p in files if rx.search(p.name)]
        if len(hits) != 1:
            raise SystemExit(
                f"归档 {name} 匹配到 {len(hits)} 个：{[h.name for h in hits]}"
            )
        found[name] = str(hits[0])
    return found


def all_files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()]


def component_files(comp: dict, extracted: dict[str, Path]) -> list[Path]:
    if comp.get("local"):
        return all_files(PROJECT / comp["local"])
    return all_files(extracted[comp["archive"]])


def prepare_extracted(manifest: dict) -> dict[str, Path]:
    seven = find_seven_zip()
    archives = discover_archives(manifest)
    tmp = Path(tempfile.mkdtemp(prefix="veldun_"))
    extracted: dict[str, Path] = {}
    for name, path in archives.items():
        dest = tmp / name
        extract(seven, path, dest)
        extracted[name] = dest
    return extracted


# ── parsers ──────────────────────────────────────────────────────────────────


def parse_tab(path: Path, encoding: str) -> dict[str, str]:
    text = decode(path.read_bytes(), encoding)
    out: dict[str, str] = {}
    for line in text.splitlines():
        if "\t" not in line:
            continue
        key, value = line.split("\t", 1)
        key = key.strip()
        if key:
            out[key] = value
    return out


def parse_ini(path: Path, encoding: str, section_name: str = "Translations"):
    text = decode(path.read_bytes(), encoding)
    out: dict[str, str] = {}
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1]
            continue
        if section != section_name or not stripped or stripped[0] in "#;":
            continue
        if "=" in line:
            key, value = line.split("=", 1)
            out[key.strip()] = value.lstrip()
    return out


def is_text_label(label: str) -> bool:
    visible = re.sub(r"<[^>]+>", "", label).strip()
    if not visible or not re.search(r"[A-Za-z]", visible):
        return False
    return len(visible) > 3 or " " in visible


def dsd_units(data: list) -> dict[int, str]:
    units: dict[int, str] = {}
    for idx, entry in enumerate(data):
        s = entry.get("string")
        if not isinstance(s, str) or "<br>" not in s:
            continue
        m = re.match(r"^(.*<br>)(.*?)(\s*)$", s, re.DOTALL)
        if m and is_text_label(m.group(2)):
            units[idx] = m.group(2).strip()
    return units


def data_relative_dsd(path: Path) -> str:
    parts = path.parts
    for i, part in enumerate(parts):
        if part.lower() == "skse":
            return "/".join(parts[i:])
    return path.name


# ── component collection ─────────────────────────────────────────────────────


def collect_variants(files: list[Path], basename: str, encoding: str, kind: str):
    """Parse every file named ``basename`` and merge them into one union.

    Returns dict: template(Path), order(list[key]), values(dict key->en),
    conflicts(dict key->set(en values)).
    """
    want = basename.casefold()
    hits = [p for p in files if p.name.casefold() == want]
    if not hits:
        raise SystemExit(f"找不到 {basename}")
    parser = parse_ini if kind == "ini" else parse_tab
    parsed = [(p, parser(p, encoding)) for p in hits]
    tmpl_path, tmpl = max(parsed, key=lambda x: len(x[1]))
    values: dict[str, str] = {}
    conflicts: dict[str, set] = {}
    for _p, kv in parsed:
        for key, value in kv.items():
            if key in values and values[key] != value:
                conflicts.setdefault(key, {values[key]}).add(value)
            else:
                values[key] = value
    return {
        "template": tmpl_path,
        "order": list(tmpl.keys()),
        "values": values,
        "conflicts": conflicts,
        "hits": [str(p) for p in hits],
    }


def collect_component(comp: dict, files: list[Path]):
    if comp["kind"] == "tween":
        source = comp["source"].replace("\\", "/").casefold()
        hits = [p for p in files if p.as_posix().casefold().endswith(source)]
        if len(hits) != 1:
            raise SystemExit(
                f"{comp['id']}: 找不到唯一源文件 {comp['source']}（命中 {len(hits)}）"
            )
        path = hits[0]
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        menu_name = data.get("menuName")
        if not isinstance(menu_name, str) or not menu_name.strip():
            raise SystemExit(f"{comp['id']}: {path.name} 缺少 menuName")
        return {"data": data, "filename": path.name, "menu_name": menu_name}
    if comp["kind"] == "dsd":
        variant = comp["variant"].casefold()
        dsd_files = [
            p
            for p in files
            if p.suffix.lower() == ".json"
            and "DynamicStringDistributor" in str(p)
            and any(part.casefold() == variant for part in p.parts)
        ]
        result = []
        for p in sorted(dsd_files):
            data = json.loads(p.read_text(encoding="utf-8"))
            units = dsd_units(data)
            if units:
                result.append((p, data_relative_dsd(p), data, units))
        return {"files": result}
    return collect_variants(files, comp["basename"], comp["encoding"], comp["kind"])


def unit_english(comp: dict, collected) -> dict[str, str]:
    out: dict[str, str] = {}
    if comp["kind"] == "tween":
        return {"menuName": collected["menu_name"]}
    if comp["kind"] == "dsd":
        for _p, rel, _data, units in collected["files"]:
            for idx, english in units.items():
                out[f"{rel}#{idx}"] = english
    else:
        out = dict(collected["values"])
    return out


def build_units(manifest: dict, extracted: dict[str, Path]):
    units: dict[str, str] = {}
    for comp in manifest["components"]:
        files = component_files(comp, extracted)
        collected = collect_component(comp, files)
        for key, english in unit_english(comp, collected).items():
            units[f"{comp['id']}::{key}"] = english
    return units


# ── inventory ────────────────────────────────────────────────────────────────


def cmd_inventory(manifest: dict) -> int:
    extracted = prepare_extracted(manifest)
    try:
        units = build_units(manifest, extracted)
        # per-component conflict report
        conflicts_by_comp = {}
        for comp in manifest["components"]:
            if comp["kind"] in ("dsd", "tween"):
                continue
            files = component_files(comp, extracted)
            c = collect_component(comp, files)
            if c["conflicts"]:
                conflicts_by_comp[comp["id"]] = c["conflicts"]
    finally:
        # extracted tmp lives under its own tempdir; remove via parent of first
        for p in {u for u in extracted.values()}:
            shutil.rmtree(p.parent, ignore_errors=True)

    old = load_json(UNITS, {}).get("units", {})
    by_comp: dict[str, int] = {}
    for key in units:
        cid = key.split("::", 1)[0]
        by_comp[cid] = by_comp.get(cid, 0) + 1
    print("条目统计:")
    for comp in manifest["components"]:
        print(f"  {comp['id']:20} {by_comp.get(comp['id'], 0):>5}  {comp['name']}")

    added = sorted(set(units) - set(old))
    removed = sorted(set(old) - set(units))
    changed = sorted(k for k in units if k in old and units[k] != old[k])
    print(
        f"\n对比上次快照: 新增 {len(added)} / 变更 {len(changed)} / 删除 {len(removed)}"
    )
    for k in added[:30]:
        print(f"  + {k}: {units[k][:70]}")
    for k in changed[:30]:
        print(f"  ~ {k}: {old[k][:40]} -> {units[k][:40]}")
    for k in removed[:30]:
        print(f"  - {k}")

    if conflicts_by_comp:
        print(
            "\n注意：同一文件多个变体间英文不一致的键（将统一采用首个变体的英文语义）："
        )
        for cid, conf in conflicts_by_comp.items():
            print(f"  {cid}: {len(conf)} 个冲突键")
            for key, vals in list(conf.items())[:10]:
                print(f"    {key}: {sorted(vals)}")

    print(f"\n合计可翻译条目: {len(units)}")
    save_json(UNITS, {"units": units})
    print(f"已写入快照 {UNITS.relative_to(HERE)}")
    return 0


# ── sync ─────────────────────────────────────────────────────────────────────


def cmd_sync() -> int:
    units = load_json(UNITS, {}).get("units", {})
    if not units:
        raise SystemExit("先跑 --inventory")
    trans = load_json(TRANSLATIONS, {})
    missing = [k for k in units if k not in trans]
    for key in sorted(missing):
        trans[key] = units[key]
    save_json(TRANSLATIONS, trans)
    print(f"translations.zh.json 新增占位 {len(missing)} 条，总 {len(trans)} 条")
    return 0


# ── rendering ────────────────────────────────────────────────────────────────


def render_tab(template: Path, encoding: str, values: dict, trans: dict, cid: str):
    text = decode(template.read_bytes(), encoding)
    nl = newline_of(text)
    out: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        if "\t" in line:
            raw_key = line.split("\t", 1)[0]
            key = raw_key.strip()
            if key in values:
                unit = f"{cid}::{key}"
                if unit not in trans:
                    raise SystemExit(f"缺少译文 {unit}")
                out.append(f"{raw_key}\t{trans[unit]}")
                seen.add(key)
                continue
        out.append(line)
    for key in values:
        if key not in seen:
            unit = f"{cid}::{key}"
            if unit not in trans:
                raise SystemExit(f"缺少译文 {unit}")
            out.append(f"{key}\t{trans[unit]}")
    return nl.join(out) + nl


def render_ini(template: Path, encoding: str, values: dict, trans: dict, cid: str):
    text = decode(template.read_bytes(), encoding)
    nl = newline_of(text)
    out: list[str] = []
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1]
            out.append(line)
            continue
        if (
            section == "Translations"
            and stripped
            and stripped[0] not in "#;"
            and "=" in line
        ):
            key = line.split("=", 1)[0].strip()
            if key in values:
                unit = f"{cid}::{key}"
                if unit not in trans:
                    raise SystemExit(f"缺少译文 {unit}")
                lead = line[: len(line) - len(line.lstrip())]
                out.append(f"{lead}{key} = {trans[unit]}")
                continue
        out.append(line)
    return nl.join(out) + nl


def render_dsd_file(data: list, rel: str, units: dict[int, str], trans: dict, cid: str):
    for idx in units:
        s = data[idx]["string"]
        m = re.match(r"^(.*<br>)(.*?)(\s*)$", s, re.DOTALL)
        prefix, middle, suffix = m.groups()
        lead = middle[: len(middle) - len(middle.lstrip())]
        unit = f"{cid}::{rel}#{idx}"
        if unit not in trans:
            raise SystemExit(f"缺少译文 {unit}")
        data[idx]["string"] = prefix + lead + trans[unit] + suffix
    return json.dumps(data, ensure_ascii=False, indent="\t")


# ── build ────────────────────────────────────────────────────────────────────


def fomod_path(dest: str) -> str:
    return dest.replace("/", "\\")


def write_info(root: Path, module_name: str, version: str) -> None:
    version_line = f"\t<Version>{version}</Version>\n" if version else ""
    info = (
        '<fomod xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:noNamespaceSchemaLocation="https://raw.githubusercontent.com/'
        'Cutleast/FOMOD-Creation-Kit/master/res/schemas/info.xsd">\n'
        f"\t<Name>{module_name}</Name>\n"
        "\t<Author>LOYINuts</Author>\n"
        f"{version_line}"
        "</fomod>\n"
    )
    (root / "fomod").mkdir(parents=True, exist_ok=True)
    (root / "fomod" / "info.xml").write_text(info, encoding="utf-8")


def render_plugin(comp: dict, recommend: bool = True) -> str:
    if recommend:
        detect = fomod_path(comp["detect"])
        descriptor = f"""\t\t\t\t\t\t<typeDescriptor>
\t\t\t\t\t\t\t<dependencyType>
\t\t\t\t\t\t\t\t<defaultType name="Optional"/>
\t\t\t\t\t\t\t\t<patterns>
\t\t\t\t\t\t\t\t\t<pattern>
\t\t\t\t\t\t\t\t\t\t<dependencies operator="And">
\t\t\t\t\t\t\t\t\t\t\t<fileDependency file="{detect}" state="Active"/>
\t\t\t\t\t\t\t\t\t\t</dependencies>
\t\t\t\t\t\t\t\t\t\t<type name="Recommended"/>
\t\t\t\t\t\t\t\t\t</pattern>
\t\t\t\t\t\t\t\t</patterns>
\t\t\t\t\t\t\t</dependencyType>
\t\t\t\t\t\t</typeDescriptor>"""
    else:
        descriptor = (
            '\t\t\t\t\t\t<typeDescriptor><type name="Optional"/></typeDescriptor>'
        )
    # ModConfig5.0.xsd requires <description> on every <plugin>.
    desc = comp.get("desc") or f"{comp['name']} 汉化。"
    desc_line = f"\t\t\t\t\t\t<description>{desc}</description>\n"
    return f"""\t\t\t\t\t<plugin name="{comp["name"]}">
{desc_line}\t\t\t\t\t\t<files>
\t\t\t\t\t\t\t<folder source="{comp["id"]}" destination="" priority="0"/>
\t\t\t\t\t\t</files>
{descriptor}
\t\t\t\t\t</plugin>"""


def render_group(name: str, gtype: str, plugins: list[str]) -> str:
    return (
        f'\t\t\t\t<group name="{name}" type="{gtype}">\n'
        '\t\t\t\t\t<plugins order="Explicit">\n'
        + "\n".join(plugins)
        + "\n\t\t\t\t\t</plugins>\n"
        "\t\t\t\t</group>"
    )


def write_module_config(root: Path, manifest: dict) -> None:
    groups: dict[str, list[dict]] = {}
    loose: list[dict] = []
    for comp in manifest["components"]:
        group_id = comp.get("group")
        if group_id:
            groups.setdefault(group_id, []).append(comp)
        else:
            loose.append(comp)

    group_defs = manifest.get("groups", {})
    rendered_groups = []
    if loose:
        rendered_groups.append(
            render_group(
                "Vel'dun UI 汉化组件",
                "SelectAny",
                [render_plugin(comp) for comp in loose],
            )
        )
    for group_id, comps in groups.items():
        gdef = group_defs.get(group_id, {})
        recommend = gdef.get("recommend", True)
        rendered_groups.append(
            render_group(
                gdef.get("name", group_id),
                gdef.get("type", "SelectAtMostOne"),
                [render_plugin(comp, recommend) for comp in comps],
            )
        )

    config = (
        '<config xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xsi:noNamespaceSchemaLocation="http://qconsulting.ca/fo3/ModConfig5.0.xsd">\n'
        f"\t<moduleName>{manifest['module_name']}</moduleName>\n"
        '\t<installSteps order="Explicit">\n'
        '\t\t<installStep name="选择汉化组件">\n'
        '\t\t\t<optionalFileGroups order="Explicit">\n'
        + "\n".join(rendered_groups)
        + "\n\t\t\t</optionalFileGroups>\n"
        "\t\t</installStep>\n"
        "\t</installSteps>\n"
        "</config>\n"
    )
    (root / "fomod").mkdir(parents=True, exist_ok=True)
    (root / "fomod" / "ModuleConfig.xml").write_text(config, encoding="utf-8")


def cmd_build(manifest: dict) -> int:
    units = load_json(UNITS, {}).get("units", {})
    trans = load_json(TRANSLATIONS, {})
    if not units:
        raise SystemExit("先跑 --inventory")
    missing = [k for k in units if k not in trans or not str(trans[k]).strip()]
    if missing:
        print(f"缺少 {len(missing)} 条译文，示例：")
        for k in missing[:20]:
            print(f"  {k}")
        raise SystemExit("译文不完整，先补齐 translations.zh.json")

    changed = [k for k in units if trans[k] == units[k]]
    if changed:
        print(f"注意：{len(changed)} 条译文仍与英文相同（可能未译）")
        for k in changed[:20]:
            print(f"  = {k}: {units[k][:60]}")

    root = Path(manifest["output_fomod"])
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)

    extracted = prepare_extracted(manifest)
    try:
        for comp in manifest["components"]:
            cid = comp["id"]
            files = component_files(comp, extracted)
            collected = collect_component(comp, files)
            outdir = root / cid
            outdir.mkdir(parents=True, exist_ok=True)
            if comp["kind"] == "tween":
                unit = f"{cid}::menuName"
                if unit not in trans:
                    raise SystemExit(f"缺少译文 {unit}")
                data = collected["data"]
                data["menuName"] = trans[unit]
                dst = outdir / "Interface" / "tweenoptions" / collected["filename"]
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(
                    json.dumps(data, ensure_ascii=False, indent="\t") + "\n",
                    encoding="utf-8",
                )
                print(f"  {cid}: {collected['filename']}")
            elif comp["kind"] == "dsd":
                for p, rel, data, u in collected["files"]:
                    rendered = render_dsd_file(data, rel, u, trans, cid)
                    dst = outdir / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text(rendered, encoding="utf-8")
                print(f"  {cid}: {len(collected['files'])} 个 json")
            else:
                values = collected["values"]
                if comp["kind"] == "ini":
                    content = render_ini(
                        collected["template"], comp["encoding"], values, trans, cid
                    )
                else:
                    content = render_tab(
                        collected["template"], comp["encoding"], values, trans, cid
                    )
                for dest in comp["outputs"]:
                    dst = outdir / dest
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(encode(content, comp["encoding"]))
                print(f"  {cid}: {len(values)} 条 -> {len(comp['outputs'])} 个文件")
    finally:
        for p in {u for u in extracted.values()}:
            shutil.rmtree(p.parent, ignore_errors=True)

    write_info(root, manifest["module_name"], manifest["version"])
    write_module_config(root, manifest)
    print(f"\nFOMOD 已生成: {root}")

    # 分发用压缩包：7z 打包目录内容，fomod/ 位于压缩包根。
    seven = find_seven_zip()
    archive = fomod_archive_path(manifest["output_fomod"])
    if archive is None:
        raise SystemExit("mods.toml 没配 [upstream] archive_root，无法确定发布包落点")
    archive = Path(archive)
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.unlink(missing_ok=True)
    subprocess.run(
        [seven, "a", "-t7z", str(archive), "*"],
        cwd=root,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    print(f"已打包: {archive}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--inventory", action="store_true", help="解包、抽取并比对英文快照"
    )
    parser.add_argument(
        "--sync", action="store_true", help="把缺失键补进 translations.zh.json"
    )
    parser.add_argument("--build", action="store_true", help="渲染中文文件并生成 FOMOD")
    args = parser.parse_args()
    manifest = load_json(MANIFEST, None)
    if manifest is None:
        raise SystemExit(f"缺少 {MANIFEST}")
    if args.inventory:
        return cmd_inventory(manifest)
    if args.sync:
        return cmd_sync()
    if args.build:
        return cmd_build(manifest)
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
