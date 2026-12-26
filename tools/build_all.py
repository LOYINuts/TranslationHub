"""
统一构建脚本：批量生成所有模组的中文翻译文件。

用法：
  uv run tools/build_all.py                 # Build all mods
  uv run tools/build_all.py --stats          # Show stats without building
  uv run tools/build_all.py modex hud-ng      # Short names or relative paths are accepted

数据驱动：翻译源位于各模组的 translations.json，构建配置位于 mods.toml。
数据源统一为各模组的 `translations.json`，配置统一放在 `mods.toml`。
支持 `line`、`json` 和单一共享的 `qt` 处理器。
"""

import argparse
import glob
import json
import logging
import os
import re
import shutil
import subprocess
import tomllib
import xml.etree.ElementTree as ET

from config import (
    ModConfig,
    ModJson,
    ModQt,
    load_repo_configs,
    matches_filter,
    setup_cli_logging,
)
from locale_utils import (
    WRITE_ENCODINGS,
    glob_line_sources,
    iter_glob_line_entries,
    load_json,
    read_lines,
    read_text,
    resolve_key_with_section,
    split_line,
    translation_format_issues,
    write_utf8,
    write_utf8_bom,
    write_utf16le_bom,
)

log = logging.getLogger(__name__)  # ponytail: named logger per spec

# ── 模组构建配置 ─────────────────────────────────────────────────────────────
# 模组配置从 mods.toml 加载，这些全局变量在 main() 中赋值
MOD_CONFIGS: list[ModConfig] = []
JSON_MODS: list = []
QT_MODS: list[ModQt] = []

# 写入器映射，键必须与 locale_utils.WRITE_ENCODINGS 一致（_self_check 断言）
WRITERS = {
    "utf16-le-bom": write_utf16le_bom,
    "utf-8-bom": write_utf8_bom,
    "utf-8": write_utf8,
}


def count_leaves(value):
    """统计嵌套字典和列表中的翻译值。"""
    if isinstance(value, dict):
        return sum(count_leaves(item) for item in value.values())
    if isinstance(value, list):
        return sum(count_leaves(item) for item in value)
    return 1


# ── 构建函数 ──────────────────────────────────────────────────────────────────


def render_line_one(cfg: ModConfig, root_dir: str) -> tuple[str, int, set[str]]:
    """Render one line-based mod without writing its output file. Returns used keys."""
    mod_path = os.path.join(root_dir, cfg.dir)
    trans_path = os.path.join(mod_path, "translations.json")
    src_path = os.path.join(mod_path, cfg.source)
    if not os.path.exists(trans_path):
        raise FileNotFoundError(f"未找到翻译源: {trans_path}")
    if not os.path.exists(src_path):
        raise FileNotFoundError(f"未找到源文件: {src_path}")

    translations = load_json(trans_path)
    lines = read_lines(src_path)
    out_lines = []
    used: set[str] = set()
    current_section = ""
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            current_section = stripped[1:-1]
            out_lines.append(line)
            continue
        if stripped.startswith(";"):
            out_lines.append(line)
            continue

        key, value = split_line(line, cfg.sep)
        if key is not None:
            lookup_key = key.strip()
            resolved = resolve_key_with_section(
                lookup_key, current_section, translations
            )
            if resolved is None:
                raise ValueError(f"{cfg.dir}: 缺少译文 {lookup_key}")
            translated = translations[resolved]
            format_issues = translation_format_issues(
                value, translated, line_based=True
            )
            if format_issues:
                raise ValueError(f"{cfg.dir} {lookup_key}: {'; '.join(format_issues)}")
            out_lines.append(f"{key}{cfg.output_sep}{translated}")
            used.add(resolved)
            continue
        out_lines.append(line)
    return "\r\n".join(out_lines) + "\r\n", len(translations), used


def render_line_group(
    cfg: ModConfig, root_dir: str
) -> tuple[list[tuple[str, str]], int, set[str]]:
    """Render a configured line-file glob with file-scoped translation keys."""
    mod_path = os.path.join(root_dir, cfg.dir)
    trans_path = os.path.join(mod_path, "translations.json")
    translations = load_json(trans_path)
    output_root = os.path.join(mod_path, cfg.output)
    artifacts = []
    used = set()
    count = 0
    for source_path in glob_line_sources(mod_path, cfg.source):
        output_lines = []
        for line, lookup, fields in iter_glob_line_entries(
            source_path, mod_path, cfg.sep, cfg.value_field, strict=True
        ):
            if lookup is None:
                output_lines.append(line)
                continue
            if lookup not in translations:
                raise ValueError(f"Missing translation: {lookup}")
            translated = translations[lookup]
            issues = translation_format_issues(
                fields[cfg.value_field], translated, line_based=True
            )
            if issues:
                raise ValueError(f"{lookup}: {'; '.join(issues)}")
            fields[cfg.value_field] = translated
            if cfg.trim_trailing_fields:
                fields[cfg.value_field + 1 :] = [
                    field.rstrip() for field in fields[cfg.value_field + 1 :]
                ]
            output_lines.append(cfg.sep.join(fields))
            used.add(lookup)
            count += 1
        # glob 模式下产物平铺到 output_root，文件名加 _zh 后缀避免覆盖源文件
        stem, ext = os.path.splitext(os.path.basename(source_path))
        artifacts.append(
            (
                os.path.join(output_root, f"{stem}_zh{ext}"),
                "\r\n".join(output_lines) + "\r\n",
            )
        )
    return artifacts, count, used


def build_one(cfg: ModConfig, root_dir: str) -> tuple[int, set[str]]:
    """Build one line task. Returns (translation count, consumed keys) for dir_extra_keys."""
    writer = WRITERS.get(cfg.encoding)
    if writer is None:
        raise ValueError(f"不支持的编码: {cfg.encoding}")
    if glob.has_magic(cfg.source):
        artifacts, count, used = render_line_group(cfg, root_dir)
        for output_path, content in artifacts:
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            writer(output_path, content)
        log.info(f"[OK] {cfg.dir}: {count} 条 -> {cfg.output}/")
        return count, used
    content, count, used = render_line_one(cfg, root_dir)
    out_path = os.path.join(root_dir, cfg.dir, cfg.output)
    writer(out_path, content)
    log.info(f"[OK] {cfg.dir}: {count} 条 -> {cfg.output}")
    return count, used


def flatten_json_values(value, prefix: str = "", out: dict | None = None) -> dict:
    """Flatten nested translation JSON to source paths."""
    out = {} if out is None else out
    if isinstance(value, dict):
        for key, child in value.items():
            flatten_json_values(child, f"{prefix}.{key}" if prefix else key, out)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            flatten_json_values(child, f"{prefix}[{index}]", out)
    else:
        out[prefix] = value
    return out


def apply_translations_to_json(obj, translations: dict, path: str = ""):
    """Apply a flat path-to-value translation map to nested JSON."""
    if isinstance(obj, dict):
        return {
            key: apply_translations_to_json(
                value, translations, f"{path}.{key}" if path else key
            )
            for key, value in obj.items()
        }
    if isinstance(obj, list):
        return [
            apply_translations_to_json(value, translations, f"{path}[{index}]")
            for index, value in enumerate(obj)
        ]
    return translations.get(path, obj)


def iter_json_string_pairs(source, translated, path=""):
    if isinstance(source, dict) and isinstance(translated, dict):
        for key in source.keys() & translated.keys():
            child_path = f"{path}.{key}" if path else key
            yield from iter_json_string_pairs(source[key], translated[key], child_path)
    elif isinstance(source, list) and isinstance(translated, list):
        for index, (source_item, translated_item) in enumerate(
            zip(source, translated, strict=False)
        ):
            yield from iter_json_string_pairs(
                source_item, translated_item, f"{path}[{index}]"
            )
    elif isinstance(source, str) and isinstance(translated, str):
        yield path, source, translated


def translation_data(jcfg: ModJson, root_dir: str):
    """Load one JSON source's translation map, optionally from a shared section."""
    mod_path = os.path.join(root_dir, jcfg.dir)
    data = load_json(os.path.join(mod_path, "translations.json"))
    if jcfg.translation_section:
        try:
            data = data[jcfg.translation_section]
        except (KeyError, TypeError):
            raise ValueError(
                f"Missing translation section: {jcfg.translation_section}"
            ) from None
    return data


def render_json_one(jcfg: ModJson, root_dir: str) -> tuple[object, int, set[str]]:
    """Render one JSON mod without writing its output file. Returns used keys."""
    mod_path = os.path.join(root_dir, jcfg.dir)
    trans_path = os.path.join(mod_path, "translations.json")
    src_path = os.path.join(mod_path, jcfg.source)
    if not os.path.exists(trans_path):
        raise FileNotFoundError(f"未找到翻译源: {trans_path}")
    if not os.path.exists(src_path):
        raise FileNotFoundError(f"未找到源文件: {src_path}")

    translations = translation_data(jcfg, root_dir)
    source_data = load_json(src_path)
    flat_translations = flatten_json_values(translations)
    source_flat = flatten_json_values(source_data)
    expected_keys = {
        key for key, value in source_flat.items() if isinstance(value, str)
    }
    missing = expected_keys - flat_translations.keys()
    if missing:
        raise ValueError(f"Missing translation keys: {sorted(missing)[:10]}")
    translated_data = apply_translations_to_json(source_data, flat_translations)
    for path, source_value, translated_value in iter_json_string_pairs(
        source_data, translated_data
    ):
        format_issues = translation_format_issues(source_value, translated_value)
        if format_issues:
            raise ValueError(f"{jcfg.dir} {path}: {'; '.join(format_issues)}")
    used = set(flat_translations) & set(source_flat)
    return translated_data, count_leaves(translations), used


def _escape_private_use(text: str) -> str:
    """私有区字形按 \\uXXXX 输出，与上游源文件写法一致。"""
    return re.sub("[\ue000-\uf8ff]", lambda m: f"\\u{ord(m.group()):04x}", text)


def build_json_one(jcfg: ModJson, root_dir: str) -> tuple[int, set[str]]:
    """Build one JSON mod. Returns (translation count, consumed keys)."""
    translated_data, count, used = render_json_one(jcfg, root_dir)
    out_path = os.path.join(root_dir, jcfg.dir, jcfg.output)
    text = _escape_private_use(
        json.dumps(translated_data, ensure_ascii=False, indent=2)
    )
    with open(out_path, "w", encoding="utf-8", newline="\n") as file:
        file.write(text + "\n")
    log.info(f"[OK] {jcfg.dir}: {count} 条 -> {jcfg.output}")
    return count, used


def render_qt_one(config: ModQt, root_dir: str) -> tuple[str, int, set[str]]:
    mod_path = os.path.join(root_dir, config.dir)
    source_path = os.path.join(mod_path, config.source)
    translation_path = os.path.join(mod_path, "translations.json")
    source_text = read_text(source_path)
    translations = load_json(translation_path)
    root = ET.fromstring(source_text)
    used = set()
    for message in root.findall(".//message"):
        source_node = message.find("source")
        if source_node is None:
            raise ValueError("Qt TS message has no source element")
        source = "".join(source_node.itertext())
        if source not in translations:
            raise ValueError(f"Missing Qt translation: {source}")
        translated = translations[source]
        issues = translation_format_issues(source, translated)
        if issues:
            raise ValueError(f"{source}: {'; '.join(issues)}")
        node = message.find("translation")
        if node is None:
            node = ET.SubElement(message, "translation")
        node.attrib.pop("type", None)
        node.text = translated
        used.add(source)
    start = source_text.find("<TS")
    closing = "</TS>"
    end = source_text.rfind(closing)
    if start < 0 or end < 0:
        raise ValueError("Invalid Qt TS root")
    end += len(closing)
    newline = "\r\n" if "\r\n" in source_text else "\n"
    body = ET.tostring(root, encoding="unicode", short_empty_elements=True)
    body = body.replace("\r\n", "\n").replace("\n", newline)
    return source_text[:start] + body + source_text[end:], len(translations), used


def release_qt_qm(ts_path: str, qm_path: str) -> None:
    """ts -> qm 交给 Qt 的 lrelease；找不到就报错，不静默跳过。"""
    exe = (
        os.environ.get("LRELEASE")
        or shutil.which("pyside6-lrelease")
        or shutil.which("lrelease")
    )
    if not exe:
        raise RuntimeError(
            "未找到 lrelease：uv sync 装 PySide6-Essentials，或设置 LRELEASE"
        )
    result = subprocess.run(
        [exe, "-silent", ts_path, "-qm", qm_path],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"lrelease 失败：{result.stderr.strip() or result.stdout.strip()}"
        )


def build_qt_one(config: ModQt, root_dir: str) -> tuple[int, set[str]]:
    """Build one Qt TS mod. Returns (translation count, consumed keys)."""
    content, count, used = render_qt_one(config, root_dir)
    output_path = os.path.join(root_dir, config.dir, config.output)
    write_utf8(output_path, content)
    log.info(f"[OK] {config.dir}: {count} 条 -> {config.output}")
    if config.qm:
        release_qt_qm(output_path, os.path.join(root_dir, config.dir, config.qm))
        log.info(f"[OK] {config.dir}: {config.output} -> {config.qm}")
    return count, used


def iter_build_tasks():
    """Yield every configured build task, including multiple files per directory."""
    yield from ((cfg, "line") for cfg in MOD_CONFIGS)
    yield from ((cfg, "json") for cfg in JSON_MODS)
    yield from ((cfg, "qt") for cfg in QT_MODS)


def task_kind(cfg) -> str:
    """Map a config object to its build type. ponytail: type comes from the class, not a parallel list."""
    if isinstance(cfg, ModConfig):
        return "line"
    if isinstance(cfg, ModJson):
        return "json"
    if isinstance(cfg, ModQt):
        return "qt"
    raise TypeError(f"未知模组配置类型: {type(cfg).__name__}")


def declared_keys(cfg, root_dir: str) -> set[str]:
    """Translation keys one config declares. Mirrors translation_data for json sections."""
    translations = load_json(os.path.join(root_dir, cfg.dir, "translations.json"))
    if task_kind(cfg) != "json":
        return set(translations)
    return set(flatten_json_values(translation_data(cfg, root_dir)))


def used_keys(cfg, root_dir: str) -> set[str]:
    """Keys the render for one config actually consumed."""
    kind = task_kind(cfg)
    if kind == "line":
        if glob.has_magic(cfg.source):
            return render_line_group(cfg, root_dir)[2]
        return render_line_one(cfg, root_dir)[2]
    if kind == "json":
        return render_json_one(cfg, root_dir)[2]
    return render_qt_one(cfg, root_dir)[2]


def unconsumed_keys(declared: set[str], used: set[str]) -> list[str]:
    """Declared keys no render consumed. Container paths stay legal while a child key is used."""
    containers: set[str] = set()
    for key in used:
        for separator in (".", "["):
            index = key.find(separator)
            while index != -1:
                containers.add(key[:index])
                index = key.find(separator, index + 1)
    return sorted(declared - used - containers)


def dir_extra_keys(
    root_dir: str,
    configs,
    filters=None,
    usage: dict[str, tuple[set[str], set[str]]] | None = None,
) -> dict[str, list[str]]:
    """Map each mod directory to declared keys that none of its configs consume.

    ponytail: union per directory, so several configs may share one translations.json.
    A config whose render raises is skipped instead of being reported as fully orphaned.
    `usage` from a finished build replaces the re-render pass.
    """
    if usage is None:
        collected: dict[str, tuple[set[str], set[str]]] = {}
        for cfg in configs:
            if not matches_filter(cfg.dir, filters or ()):
                continue
            try:
                declared = declared_keys(cfg, root_dir)
                used = used_keys(cfg, root_dir)
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                json.JSONDecodeError,
                UnicodeDecodeError,
                ET.ParseError,
            ) as exc:
                log.debug(f"{cfg.dir} 多余键检查跳过: {exc}")
                continue
            acc_declared, acc_used = collected.setdefault(cfg.dir, (set(), set()))
            collected[cfg.dir] = (acc_declared | declared, acc_used | used)
        usage = collected
    return {
        mod_dir: extra
        for mod_dir, (declared, used) in sorted(usage.items())
        if matches_filter(mod_dir, filters or ())
        and (extra := unconsumed_keys(declared, used))
    }


def build_all(root_dir: str, filters: set[str] | None = None) -> dict:
    """构建所有（或指定）模组，返回统计信息。"""
    # 计算总数用于进度显示
    all_mods = list(iter_build_tasks())

    if filters:
        all_mods = [
            (cfg, typ) for cfg, typ in all_mods if matches_filter(cfg.dir, filters)
        ]

    total_count = len(all_mods)
    succeeded = []
    failed = []
    skipped = []
    total_entries = 0
    usage: dict[str, tuple[set[str], set[str]]] = {}
    for current, (cfg, mod_type) in enumerate(all_mods, 1):
        log.info(f"[{current}/{total_count}] {cfg.dir}")

        try:
            if mod_type == "line":
                count, used = build_one(cfg, root_dir)
            elif mod_type == "json":
                count, used = build_json_one(cfg, root_dir)
            elif mod_type == "qt":
                count, used = build_qt_one(cfg, root_dir)
            else:
                raise TypeError(f"未知模组类型: {mod_type}")

            acc_declared, acc_used = usage.setdefault(cfg.dir, (set(), set()))
            usage[cfg.dir] = (
                acc_declared | declared_keys(cfg, root_dir),
                acc_used | used,
            )

            if count > 0:
                succeeded.append(cfg.dir)
                total_entries += count
            else:
                skipped.append(cfg.dir)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            RuntimeError,
            json.JSONDecodeError,
            UnicodeDecodeError,
            ET.ParseError,
        ) as e:
            log.error(f"构建失败 {cfg.dir}: {e}")
            failed.append((cfg.dir, str(e)))

    failed_dirs = {mod_dir for mod_dir, _ in failed}
    for mod_dir, extra in dir_extra_keys(
        root_dir, [cfg for cfg, _ in all_mods], usage=usage
    ).items():
        if mod_dir in failed_dirs:
            continue
        message = f"未使用键 {len(extra)} 个：{', '.join(extra[:5])}"
        log.error(f"[多余] {mod_dir}: {message}")
        failed.append((mod_dir, message))

    return {
        "succeeded": succeeded,
        "failed": failed,
        "skipped": skipped,
        "total_entries": total_entries,
    }


def display_width(s: str) -> int:
    """终端显示宽度：CJK 字符占 2 格。"""
    return sum(2 if ord(ch) > 0x2E7F else 1 for ch in s)


def pad_cjk(s: str, width: int) -> str:
    """按显示宽度右补空格对齐。"""
    return s + " " * max(0, width - display_width(s))


def _load_translation_count(path: str) -> int | None:
    """读取 translations.json 并统计条目数（嵌套 JSON 按叶子计数）。"""
    if not os.path.exists(path):
        return None
    return count_leaves(load_json(path))


def show_stats(root_dir: str):
    """统计各模组翻译数据。"""
    name_w = 64
    # 为保持表格对齐，用 print 而非 logging
    print(f"{pad_cjk('模组', name_w)}{pad_cjk('条目数', 8)} 类型")
    print("-" * 80)
    total = 0

    seen: set[str] = set()
    for cfg, mod_type in iter_build_tasks():
        if cfg.dir in seen:
            continue
        seen.add(cfg.dir)
        count = _load_translation_count(
            os.path.join(root_dir, cfg.dir, "translations.json")
        )
        if count is not None:
            total += count
            print(f"{pad_cjk(cfg.dir, name_w)}{count:<8} {mod_type}")
        else:
            print(f"{pad_cjk(cfg.dir, name_w)}{'-':<8} MISS")
    print("-" * 80)
    print(f"{pad_cjk('总计', name_w)}{total:<8}")


def _self_check() -> None:
    assert set(WRITERS) == set(WRITE_ENCODINGS), "WRITERS 与 WRITE_ENCODINGS 不同步"

    # output 与 source 同路径会让构建静默覆盖英文源
    for build in (
        lambda: ModConfig("m", "x.txt", "x.txt"),
        lambda: ModJson("m", "x.json", "x.json"),
        lambda: ModQt("m", "x.ts", "x.ts"),
    ):
        try:
            build()
        except ValueError:
            pass
        else:
            raise AssertionError("同路径 source/output 未被拒绝")
    ModJson("m", "x.json")  # 自动推导 _zh 名，应当通过

    source = {"section": {"label": "nested"}, "label": "root"}
    translations = flatten_json_values({"section": {"label": "嵌套"}, "label": "根"})
    assert apply_translations_to_json(source, translations) == {
        "section": {"label": "嵌套"},
        "label": "根",
    }
    assert count_leaves({"records": ["first", "second"], "one": "third"}) == 3
    assert (
        apply_translations_to_json(source, {"label": "根"})["section"]["label"]
        == "nested"
    )

    # dir_extra_keys 复用构建期 usage 时必须与重新渲染得到同一结果
    import tempfile

    with tempfile.TemporaryDirectory() as root:
        os.makedirs(os.path.join(root, "m"))
        with open(os.path.join(root, "m", "en.json"), "w", encoding="utf-8") as file:
            json.dump({"a": "A"}, file)
        with open(
            os.path.join(root, "m", "translations.json"), "w", encoding="utf-8"
        ) as file:
            json.dump({"a": "甲", "extra": "多余"}, file, ensure_ascii=False)
        cfg = ModJson("m", "en.json", "zh.json")
        auto = dir_extra_keys(root, [cfg])
        reused = dir_extra_keys(
            root,
            [cfg],
            usage={cfg.dir: (declared_keys(cfg, root), used_keys(cfg, root))},
        )
        assert auto == reused, (auto, reused)
        assert auto == {cfg.dir: ["extra"]}, auto

        # 单文件 line 缺键必须报错，不能静默把英文混进产物
        lc = os.path.join(root, "lc")
        os.mkdir(lc)
        with open(os.path.join(lc, "en.txt"), "w", encoding="utf-8") as file:
            file.write("a\tA\nb\tB\n")
        with open(os.path.join(lc, "translations.json"), "w", encoding="utf-8") as file:
            json.dump({"a": "甲"}, file, ensure_ascii=False)
        try:
            render_line_one(
                ModConfig("lc", "en.txt", "zh.txt", sep="\t", encoding="utf-8"), root
            )
        except ValueError:
            pass
        else:
            raise AssertionError("单文件 line 缺键未被拒绝")
    print("self-check OK")


# ── 入口 ─────────────────────────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(
        description="批量生成模组的中文翻译文件",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
本地门禁 (sync→build→verify, 非零即失败):
  uv run tools/sync_translation.py <mod> --check
  uv run tools/build_all.py --dry-run <mod> && uv run tools/build_all.py <mod> && uv run tools/verify_translation.py <mod>
""",
    )
    parser.add_argument(
        "mods", nargs="*", help="要构建的模组（完整路径或 basename），留空则构建所有"
    )
    parser.add_argument(
        "--stats", action="store_true", help="统计模组翻译数据，不执行构建"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="预检：渲染全部任务但不写文件，失败返回非零",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="显示详细日志")
    parser.add_argument("--self-check", action="store_true", help="运行构建逻辑自检")

    args = parser.parse_args()

    if args.self_check:
        _self_check()
        return 0

    setup_cli_logging(verbose=args.verbose)

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # 加载配置 ponytail: single loader in config.py
    global MOD_CONFIGS, JSON_MODS, QT_MODS
    try:
        MOD_CONFIGS, JSON_MODS, QT_MODS = load_repo_configs(root)
        log.info(
            f"从 mods.toml 加载配置：{len(MOD_CONFIGS)} line + {len(JSON_MODS)} json + {len(QT_MODS)} qt"
        )
    except (OSError, ValueError, tomllib.TOMLDecodeError) as e:
        log.error(f"无法加载 mods.toml: {e}")
        return 1
    # 统计模式
    if args.stats:
        show_stats(root)
        return 0

    # 过滤器
    filters = set(args.mods) if args.mods else None

    if filters and not any(
        matches_filter(cfg.dir, filters) for cfg, _ in iter_build_tasks()
    ):
        log.error(f"未找到模组: {', '.join(sorted(filters))}")
        return 2

    # 预检模式：渲染每个任务但不写文件，捕获缺键/占位符错误
    if args.dry_run:
        all_mods = list(iter_build_tasks())

        if filters:
            all_mods = [
                (cfg, typ) for cfg, typ in all_mods if matches_filter(cfg.dir, filters)
            ]

        print(f"预检 {len(all_mods)} 个任务（不写文件）:")
        failed = []
        for cfg, mod_type in all_mods:
            try:
                used_keys(cfg, root)
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                json.JSONDecodeError,
                UnicodeDecodeError,
                ET.ParseError,
            ) as e:
                log.error(f"[预检失败] {cfg.dir}: {e}")
                failed.append(cfg.dir)
            else:
                print(f"  - {cfg.dir} ({mod_type})")
        print(f"预检通过 {len(all_mods) - len(failed)} / {len(all_mods)}")
        return 1 if failed else 0

    # 执行构建
    result = build_all(root, filters)

    # 显示详细摘要
    print("\n" + "=" * 60)
    print("构建完成")
    print("=" * 60)
    print(f"成功: {len(result['succeeded'])}")
    print(f"失败: {len(result['failed'])}")
    print(f"跳过: {len(result['skipped'])}")
    print(f"总翻译条目: {result['total_entries']}")

    if result["failed"]:
        print("\n失败模组:")
        for mod_dir, error in result["failed"]:
            print(f"  - {mod_dir}: {error}")

    if result["skipped"]:
        print("\n跳过模组 (无翻译或文件缺失):")
        for mod_dir in result["skipped"][:5]:
            print(f"  - {mod_dir}")
        if len(result["skipped"]) > 5:
            print(f"  ... 及其他 {len(result['skipped']) - 5} 个")

    print("=" * 60)
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
