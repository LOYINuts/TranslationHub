"""
同步翻译工具：检测英文源文件中的新词条，更新 translations.json

用法：
  uv run tools/sync_translation.py custommarkers --check        # 检查缺失词条和英文变更
  uv run tools/sync_translation.py custommarkers --sync         # 自动添加缺失词条（英文原文作为占位）
  uv run tools/sync_translation.py custommarkers --interactive  # 交互式添加翻译
  uv run tools/sync_translation.py custommarkers --accept-source # 确认英文变更并更新基线
  uv run tools/sync_translation.py custommarkers --changed        # 列出原文变更的键及现译文
  uv run tools/sync_translation.py --all --check                # 检查所有模组
"""

import glob
import json
import logging
import os
import re
import xml.etree.ElementTree as ET

from build_all import flatten_json_values
from config import (
    ModConfig,
    ModJson,
    ModQt,
    load_repo_configs,
    matches_filter,
    setup_cli_logging,
)
from locale_utils import (
    format_tokens,
    glob_line_sources,
    iter_glob_line_entries,
    load_json,
    read_lines,
    read_text,
    split_line,
)
from source_baseline import (
    baseline_path,
    compare_baseline,
    describe_baseline,
    source_key,
    update_baseline,
)

log = logging.getLogger(__name__)  # ponytail: named logger per spec


def extract_keys_from_source(
    source_path: str, sep: str | None
) -> tuple[dict[str, str], dict[str, str]]:
    """从英文源文件提取所有 key=value 对。

    返回: ({完整键: 英文值}, {完整键: 裸键})。裸键用于匹配未带节前缀的旧译文。
    """
    lines = read_lines(source_path)
    keys: dict[str, str] = {}
    bare_keys: dict[str, str] = {}
    current_section = ""

    for line in lines:
        stripped = line.strip()

        # 跟踪节
        if stripped.startswith("[") and stripped.endswith("]"):
            current_section = stripped[1:-1]
            continue

        # 跳过注释
        if stripped.startswith(";"):
            continue

        # 解析键值对
        key, val = split_line(line, sep)
        if key is not None and val is not None:
            lookup_key = key.strip()
            # 构建完整键（带节前缀）
            if current_section and not lookup_key.startswith(f"{current_section}."):
                full_key = f"{current_section}.{lookup_key}"
            else:
                full_key = lookup_key
            if full_key in keys and keys[full_key] != val.strip():
                log.warning(f"重复键且英文不同：{full_key}")
            keys[full_key] = val.strip()
            bare_keys[full_key] = lookup_key

    return keys, bare_keys


def find_missing_keys(
    mod_config: ModConfig, mod_path: str
) -> tuple[dict[str, str], set[str], dict[str, str]]:
    """找出 translations.json 中缺失的键，并返回已翻译键的当前英文。

    返回: (缺失的 {key: 英文值}, translations.json 中的键集合,
           已翻译键 -> 当前英文值)
    """
    is_glob = glob.has_magic(mod_config.source)
    bare_keys: dict[str, str] = {}
    if is_glob:
        source_keys = {}
        for source_path in glob_line_sources(mod_path, mod_config.source):
            for _line, glob_key, fields in iter_glob_line_entries(
                source_path,
                mod_path,
                mod_config.sep,
                mod_config.value_field,
                strict=False,
            ):
                if glob_key is not None:
                    source_keys[glob_key] = fields[mod_config.value_field].strip()
                    bare_keys[glob_key] = glob_key
    else:
        source_path = os.path.join(mod_path, mod_config.source)
        if not os.path.exists(source_path):
            raise FileNotFoundError(f"源文件不存在: {source_path}")
        source_keys, bare_keys = extract_keys_from_source(source_path, mod_config.sep)
    trans_path = os.path.join(mod_path, "translations.json")
    translations = load_json(trans_path) if os.path.exists(trans_path) else {}
    if not isinstance(translations, dict):
        raise TypeError(f"翻译源必须是 JSON 对象: {trans_path}")

    trans_keys = set(translations)
    missing = {}
    current = {}
    for full_key, en_value in source_keys.items():
        bare_key = bare_keys.get(full_key, full_key)
        if full_key in trans_keys:
            lookup = full_key
        elif not is_glob and bare_key in trans_keys:
            lookup = bare_key
        else:
            missing[full_key] = en_value
            continue
        if lookup in current and current[lookup] != en_value:
            raise ValueError(
                f"键 {lookup} 在不同节中的英文不一致，无法共用译文；"
                "请在 translations.json 使用节前缀"
            )
        current[lookup] = en_value
    return missing, trans_keys, current


def find_missing_json(
    jcfg: ModJson, mod_path: str
) -> tuple[dict[str, str], set[str], dict[str, str]]:
    """Diff flat source keys vs flat translation keys. ponytail: reuse build flatten."""
    src = flatten_json_values(load_json(os.path.join(mod_path, jcfg.source)))
    trans_path = os.path.join(mod_path, "translations.json")
    trans = load_json(trans_path) if os.path.exists(trans_path) else {}
    if jcfg.translation_section:
        trans = trans.get(jcfg.translation_section, {})
    trans = flatten_json_values(trans)
    want = {k: v for k, v in src.items() if isinstance(v, str)}
    missing = {k: want[k] for k in sorted(set(want) - set(trans))}
    current = {k: want[k] for k in want if k in trans}
    return missing, set(trans), current


def _qt_messages(cfg: ModQt, mod_path: str) -> list[str]:
    """列出 Qt TS 里的全部源文，保持文件顺序。"""
    root = ET.fromstring(read_text(os.path.join(mod_path, cfg.source)))
    return [
        "".join(message.find("source").itertext())
        for message in root.findall(".//message")
        if message.find("source") is not None
    ]


def find_missing_qt(qcfg: ModQt, mod_path: str):
    msgs = _qt_messages(qcfg, mod_path)
    trans_path = os.path.join(mod_path, "translations.json")
    trans = load_json(trans_path) if os.path.exists(trans_path) else {}
    missing = {m: m for m in msgs if m not in trans}
    return missing, set(trans)


def _source_leaf_paths(source, targets: set[str]) -> dict[str, tuple]:
    """把扁平键映射回源 JSON 的真实结构路径。

    `flatten_json_values` 用点号拼接字典键，源键本身带点时无法再反向
    split。这里直接遍历源结构，路径由遍历过程产生，键里的点保持原样。
    同一个扁平键对应多条结构路径时视为歧义，拒绝写入。
    """
    found: dict[str, list[tuple]] = {}

    def walk(value, path: tuple, flat: str) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                child_flat = f"{flat}.{key}" if flat else key
                child_path = (*path, key)
                if isinstance(child, str):
                    if child_flat in targets:
                        found.setdefault(child_flat, []).append(child_path)
                else:
                    walk(child, child_path, child_flat)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                child_flat = f"{flat}[{index}]"
                child_path = (*path, index)
                if isinstance(child, str):
                    if child_flat in targets:
                        found.setdefault(child_flat, []).append(child_path)
                else:
                    walk(child, child_path, child_flat)

    if isinstance(source, str):
        raise TypeError("源 JSON 根节点是字符串，无法写入嵌套翻译")
    walk(source, (), "")
    paths: dict[str, tuple] = {}
    for key in targets:
        matches = found.get(key, [])
        if not matches:
            raise ValueError(f"无法在源 JSON 中定位键: {key}")
        if len(matches) > 1:
            raise ValueError(f"源 JSON 中键路径不唯一: {key}")
        paths[key] = matches[0]
    return paths


def _set_structured_path(root, path: tuple, value) -> None:
    """按结构路径写入；类型不匹配时报错，不猜测用户原本想写什么。"""
    if not path:
        raise ValueError("空路径无法写入嵌套翻译")
    node = root
    for depth, part in enumerate(path):
        last = depth == len(path) - 1
        next_part = path[depth + 1] if not last else None
        if isinstance(part, int):
            if not isinstance(node, list):
                raise TypeError(f"翻译源结构不匹配（应为列表）: {path}")
            while len(node) <= part:
                node.append(None)
            if last:
                node[part] = value
                continue
            want = [] if isinstance(next_part, int) else {}
            if node[part] is None:
                node[part] = want
            elif not isinstance(node[part], type(want)):
                raise TypeError(f"翻译源结构不匹配: {path}")
            node = node[part]
        else:
            if not isinstance(node, dict):
                raise TypeError(f"翻译源结构不匹配（应为对象）: {path}")
            if last:
                node[part] = value
                continue
            want = [] if isinstance(next_part, int) else {}
            if part not in node:
                node[part] = want
            elif not isinstance(node[part], type(want)):
                raise TypeError(f"翻译源结构不匹配: {path}")
            node = node[part]


def _nested_shape(translations) -> bool:
    return isinstance(translations, dict) and any(
        isinstance(v, (dict, list)) for v in translations.values()
    )


def sync_translations(
    mod_path: str,
    missing: dict,
    interactive: bool = False,
    section: str | None = None,
    source_path: str | None = None,
) -> set[str]:
    """Append missing keys with EN placeholder while preserving shared sections.

    嵌套 translations.json 用源 JSON 的结构路径写入，不能把扁平键按点号
    split，否则源键本身带点时会丢值。
    """
    trans_path = os.path.join(mod_path, "translations.json")
    translations = load_json(trans_path) if os.path.exists(trans_path) else {}
    target = translations
    if section:
        if not isinstance(translations, dict):
            raise ValueError(f"翻译源必须是 JSON 对象: {trans_path}")
        target = translations.setdefault(section, {})
    nested = _nested_shape(target)
    paths: dict[str, tuple] = {}
    if nested:
        if not source_path:
            raise ValueError("嵌套 translations.json 缺少源 JSON，无法安全写入新键")
        paths = _source_leaf_paths(load_json(source_path), set(missing))
    added = set()
    for key in sorted(missing):
        if interactive:
            print(f"\n[{key}]")
            print(f"  英文: {missing[key]}")
            try:
                typed = input("  中文: ").strip()
            except EOFError:
                raise ValueError("非交互环境无法读取交互输入") from None
            target_value = typed or missing[key]
        else:
            target_value = missing[key]
        if nested:
            _set_structured_path(target, paths[key], target_value)
        else:
            target[key] = target_value
        added.add(key)
    tmp_path = trans_path + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(translations, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp_path, trans_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    log.info(f"已更新 {trans_path}，新增 {len(added)} 条")
    return added


def _short(value: str, limit: int = 160) -> str:
    """压缩成一行，用于 --changed 输出。"""
    text = " ".join(value.split())
    return text if len(text) <= limit else text[:limit] + "…"


def translation_values(kind: str, cfg, mod_path: str) -> dict[str, str]:
    """当前译文，键空间与 find_missing_* 返回的 current 一致。"""
    trans_path = os.path.join(mod_path, "translations.json")
    if not os.path.exists(trans_path):
        return {}
    data = load_json(trans_path)
    if not isinstance(data, dict):
        return {}
    if kind == "json":
        section = getattr(cfg, "translation_section", None)
        if section:
            data = data.get(section, {})
        return flatten_json_values(data)
    return {k: v for k, v in data.items() if isinstance(v, str)}


def english_sentence_like(text: str) -> bool:
    """像需要翻译的普通英文句子；模组名、ID、URL、格式串不算。

    标点不能作为排除条件：绝大多数英文句子都以句号结尾。这里先去掉
    占位符和标记，再按词数、大小写和 URL/路径/标识符特征判断。
    """
    if not isinstance(text, str) or len(text) < 15:
        return False
    if re.search(r"[一-鿿]", text):
        return False
    if re.search(r"https?://|www\.|[/\\@]", text):
        return False
    cleaned = text
    for token in format_tokens(text):
        cleaned = cleaned.replace(token, " ")
    if not re.search(r"\s", cleaned.strip()):
        return False
    words = re.findall(r"[A-Za-z]+", cleaned)
    if len(words) < 3:
        return False
    if any(char in cleaned for char in "{}%=_$[]|"):
        return False
    return sum(1 for word in words if word.islower() and len(word) > 2) >= 2


def _untranslated_from_values(current: dict[str, str], zh: dict[str, str]) -> list[str]:
    """译文仍等于英文原文的普通句子键。"""
    return sorted(
        key
        for key, en in current.items()
        if zh.get(key) == en and english_sentence_like(en)
    )


def untranslated_keys(kind: str, cfg, mod_path: str) -> list[str]:
    """译文仍等于英文原文的普通句子键。"""
    try:
        if kind == "qt":
            trans_path = os.path.join(mod_path, "translations.json")
            if not os.path.exists(trans_path):
                return []
            translations = load_json(trans_path)
            if not isinstance(translations, dict):
                return []
            return sorted(
                {
                    message
                    for message in _qt_messages(cfg, mod_path)
                    if translations.get(message) == message
                    and english_sentence_like(message)
                }
            )
        current = (
            find_missing_keys(cfg, mod_path)[2]
            if kind == "line"
            else find_missing_json(cfg, mod_path)[2]
        )
        zh = translation_values(kind, cfg, mod_path)
    except (
        OSError,
        ValueError,
        TypeError,
        json.JSONDecodeError,
        UnicodeDecodeError,
        ET.ParseError,
    ):
        return []
    return _untranslated_from_values(current, zh)


def print_changed(changed: dict[str, tuple[str, str]], zh: dict[str, str]) -> None:
    """逐条列出原文变更的键、旧/新英文和现译文，供人工对照修改。"""
    if not changed:
        return
    print(f"\n[变更] {len(changed)} 个已翻译键的英文原文已变化，逐条核对现译文：")
    for key, (old, new) in sorted(changed.items()):
        print(f"\n  {key}")
        print(f"    旧英文: {_short(old)}")
        print(f"    新英文: {_short(new)}")
        print(f"    现译文: {zh.get(key, '（缺失）')}")


def process_task(
    kind: str,
    cfg,
    mod_path: str,
    check_only: bool,
    interactive: bool,
    *,
    accept_source: bool = False,
    allow_write: bool = False,
    show_changed: bool = False,
    assume_yes: bool = False,
) -> bool:
    """Process one task. Return True when issues remain or processing fails."""
    log.info(f"\n检查模组: {cfg.dir} ({kind})")
    current: dict[str, str] = {}
    try:
        if kind == "line":
            missing, existing, current = find_missing_keys(cfg, mod_path)
        elif kind == "json":
            missing, existing, current = find_missing_json(cfg, mod_path)
        else:
            missing, existing = find_missing_qt(cfg, mod_path)
        changed, unbaselined, initialized = {}, [], True
        if kind in ("line", "json") and current:
            changed, unbaselined, initialized = compare_baseline(
                mod_path, source_key(kind, cfg), current
            )
    except (
        OSError,
        ValueError,
        TypeError,
        json.JSONDecodeError,
        UnicodeDecodeError,
        ET.ParseError,
    ) as exc:
        log.error(f"检查失败: {exc}")
        return True

    if show_changed:
        # 详细逐条模式：不再重复 describe_baseline 的变更摘要
        for line in describe_baseline({}, unbaselined, initialized):
            print(line)
        print_changed(changed, translation_values(kind, cfg, mod_path))
    else:
        for line in describe_baseline(changed, unbaselined, initialized):
            print(line)

    if missing:
        print(f"\n发现 {len(missing)} 个新词条需要翻译：")
        for key, en_value in sorted(missing.items()):
            print(f'  {key} = "{en_value}"')

    if show_changed:
        # 只读：列完就走，不写基线、不判失败
        return False

    if check_only:
        pending: set[str] = set()
        if kind in ("line", "json") and current:
            try:
                zh_check = translation_values(kind, cfg, mod_path)
            except (
                OSError,
                ValueError,
                TypeError,
                json.JSONDecodeError,
                UnicodeDecodeError,
            ) as exc:
                log.error(f"读取译文失败: {exc}")
                return True
            pending = set(_untranslated_from_values(current, zh_check))
        elif kind == "qt":
            pending = set(untranslated_keys(kind, cfg, mod_path))
        if pending:
            log.warning("%d 条译文仍与英文原文相同（疑似未译）", len(pending))
        return bool(
            missing
            or changed
            or unbaselined
            or pending
            or (current and not initialized)
        )

    added: set[str] = set()
    if missing and allow_write:
        prompt = (
            "交互式添加翻译？[y/N] " if interactive else "自动添加（英文占位）？[y/N] "
        )
        if assume_yes:
            answer = "y"
        else:
            try:
                answer = input(f"\n{prompt}").strip().lower()
            except EOFError:
                log.error("非交互环境无法确认，请加 --yes 或去掉写命令")
                return True
        if answer == "y":
            try:
                added = sync_translations(
                    mod_path,
                    missing,
                    interactive,
                    getattr(cfg, "translation_section", None)
                    if kind == "json"
                    else None,
                    source_path=os.path.join(mod_path, cfg.source)
                    if kind == "json"
                    else None,
                )
            except (
                OSError,
                ValueError,
                TypeError,
                json.JSONDecodeError,
                UnicodeDecodeError,
            ) as exc:
                log.error(f"同步失败: {exc}")
                return True
            current.update({key: missing[key] for key in added})

    remaining = set(missing) - added
    untranslated: set[str] = set()
    zh: dict[str, str] = {}
    if kind in ("line", "json") and current:
        try:
            zh = translation_values(kind, cfg, mod_path)
        except (
            OSError,
            ValueError,
            TypeError,
            json.JSONDecodeError,
            UnicodeDecodeError,
        ) as exc:
            log.error(f"读取译文失败: {exc}")
            return True
        untranslated = set(_untranslated_from_values(current, zh))
    elif kind == "qt":
        untranslated = set(untranslated_keys(kind, cfg, mod_path))
    if untranslated:
        log.warning(
            "%d 条译文仍与英文原文相同（疑似未译），基线不收录；补齐后重跑 --accept-source",
            len(untranslated),
        )

    if kind in ("line", "json") and current and not remaining:
        try:
            if accept_source:
                accepted = {
                    key: value
                    for key, value in current.items()
                    if key not in untranslated
                }
                update_baseline(mod_path, source_key(kind, cfg), accepted, replace=True)
            else:
                # 只把真正翻译过的键写进基线：英文占位符、以及译文仍等于
                # 原文的句子都不算确认。新加的键即使本轮已翻译，也可以直接收录。
                candidates = {
                    key: value
                    for key, value in current.items()
                    if (not initialized or key in unbaselined or key in added)
                    and key in zh
                    and zh[key] != value
                    and key not in untranslated
                }
                if candidates:
                    update_baseline(
                        mod_path, source_key(kind, cfg), candidates, replace=False
                    )
            changed, unbaselined, initialized = compare_baseline(
                mod_path, source_key(kind, cfg), current
            )
        except (OSError, ValueError, TypeError) as exc:
            log.error(f"英文基线处理失败: {exc}")
            return True
    elif remaining:
        log.warning(
            f"{len(remaining)} 条缺键未译，基线未写入；补齐后重跑 --accept-source"
        )

    if not missing and not changed and not unbaselined and (initialized or not current):
        log.info(f"[OK] 无缺失词条（已有 {len(existing)} 条翻译）")
    if missing and not added:
        return True
    return bool(changed or unbaselined or untranslated or (current and not initialized))


def _self_check() -> None:
    import contextlib
    import io
    import tempfile

    assert english_sentence_like("A simple hood worn by mages.")
    assert english_sentence_like("Press E to open the chest.")
    assert english_sentence_like("%1 files were hashed")
    assert not english_sentence_like("True Directional Movement")
    assert not english_sentence_like("C:/Path/To/Data")
    assert not english_sentence_like("some.long.identifier")
    assert not english_sentence_like("condition[%zu]: kind=%d function=%u")

    try:
        _source_leaf_paths({"a.b": "x", "a": {"b": "y"}}, {"a.b"})
    except ValueError:
        pass
    else:
        raise AssertionError("歧义路径未被拒绝")

    with tempfile.TemporaryDirectory() as root:
        mod_path = os.path.join(root, "mod")
        os.mkdir(mod_path)
        with open(os.path.join(mod_path, "a.ts"), "w", encoding="utf-8") as file:
            file.write(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                '<TS version="2.1"><context><name>C</name><message>'
                "<source>A simple hood worn by mages.</source>"
                '<translation type="unfinished"></translation>'
                "</message></context></TS>\n"
            )
        with open(
            os.path.join(mod_path, "translations.json"), "w", encoding="utf-8"
        ) as file:
            json.dump(
                {"A simple hood worn by mages.": "A simple hood worn by mages."},
                file,
                ensure_ascii=False,
            )
        qt_cfg = ModQt("mod", "a.ts", "a_zh.ts")
        assert untranslated_keys("qt", qt_cfg, mod_path) == [
            "A simple hood worn by mages."
        ]

    sentence = "This item's preview is still loading."
    key = f"strings.{sentence}"
    with tempfile.TemporaryDirectory() as root:
        mod_path = os.path.join(root, "mod")
        os.mkdir(mod_path)
        with open(os.path.join(mod_path, "en.json"), "w", encoding="utf-8") as file:
            json.dump({"strings": {sentence: sentence}}, file, ensure_ascii=False)
        with open(
            os.path.join(mod_path, "translations.json"), "w", encoding="utf-8"
        ) as file:
            json.dump({"strings": {"Existing.": "已有译文"}}, file, ensure_ascii=False)
        sync_translations(
            mod_path,
            {key: sentence},
            source_path=os.path.join(mod_path, "en.json"),
        )
        data = load_json(os.path.join(mod_path, "translations.json"))
        assert data["strings"][sentence] == sentence, data
        assert not any(isinstance(value, dict) for value in data["strings"].values()), (
            data
        )

    with tempfile.TemporaryDirectory() as root:
        mod_path = os.path.join(root, "mod")
        os.mkdir(mod_path)
        with open(os.path.join(mod_path, "en.json"), "w", encoding="utf-8") as file:
            json.dump({"a": "A simple hood worn by mages."}, file, ensure_ascii=False)
        cfg = ModJson("mod", "en.json", "zh.json")
        log.disabled = True
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                failed = process_task(
                    "json",
                    cfg,
                    mod_path,
                    False,
                    False,
                    allow_write=True,
                    assume_yes=True,
                )
        finally:
            log.disabled = False
        assert failed is True
        assert not os.path.exists(baseline_path(mod_path)), "英文占位不应写基线"
        assert untranslated_keys("json", cfg, mod_path) == ["a"]

    with tempfile.TemporaryDirectory() as root:
        mod_path = os.path.join(root, "mod")
        os.mkdir(mod_path)
        with open(os.path.join(mod_path, "en.json"), "w", encoding="utf-8") as file:
            json.dump({"a": "A simple hood worn by mages."}, file, ensure_ascii=False)
        with open(
            os.path.join(mod_path, "translations.json"), "w", encoding="utf-8"
        ) as file:
            json.dump({"a": "法师常戴的一种简单兜帽。"}, file, ensure_ascii=False)
        cfg = ModJson("mod", "en.json", "zh.json")
        log.disabled = True
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                failed = process_task("json", cfg, mod_path, False, False)
        finally:
            log.disabled = False
        assert failed is False
        assert os.path.exists(baseline_path(mod_path)), "已翻译键应写入基线"
    print("self-check OK")


def main():
    import argparse

    parser = argparse.ArgumentParser(description="同步翻译工具")
    parser.add_argument("mods", nargs="*", help="模组名称（支持短名或完整路径）")
    parser.add_argument("--all", action="store_true", help="处理所有模组")
    parser.add_argument("--check", action="store_true", help="仅检查，不修改")
    parser.add_argument("--sync", action="store_true", help="自动同步（英文占位）")
    parser.add_argument("--interactive", action="store_true", help="交互式输入翻译")
    parser.add_argument(
        "--accept-source",
        action="store_true",
        help="确认英文源变更并更新基线（首次运行即初始化）",
    )
    parser.add_argument(
        "--changed",
        action="store_true",
        help="列出英文原文已变更的键及其现译文，便于人工核对修改",
    )
    parser.add_argument(
        "--yes", action="store_true", help="配合 --sync/--interactive 跳过同步确认"
    )
    parser.add_argument("--self-check", action="store_true", help="运行同步逻辑自检")
    parser.add_argument("--verbose", "-v", action="store_true", help="显示详细日志")

    args = parser.parse_args()
    if args.self_check:
        _self_check()
        return 0
    setup_cli_logging(
        verbose=args.verbose
    )  # ponytail: logging set up in main, not at import
    if args.check and (
        args.sync or args.interactive or args.accept_source or args.changed
    ):
        parser.error(
            "--check 不能与 --sync/--interactive/--accept-source/--changed 同时使用"
        )
    if args.changed and (args.sync or args.interactive or args.accept_source):
        parser.error(
            "--changed 只读，不能与 --sync/--interactive/--accept-source 同时使用"
        )
    if args.yes and not (args.sync or args.interactive):
        parser.error("--yes 只能配合 --sync 或 --interactive")

    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    line_configs, json_configs, qt_configs = load_repo_configs(root_dir)
    tasks = (
        [("line", c) for c in line_configs]
        + [("json", c) for c in json_configs]
        + [("qt", c) for c in qt_configs]
    )
    selection_failed = False
    if args.all:
        picked = tasks
    elif args.mods:
        # ponytail: one matcher from config.py; report unknown names once
        known = {c.dir for _, c in tasks}
        for name in args.mods:
            if not any(matches_filter(d, {name}) for d in known):
                log.error(f"未找到模组: {name}")
                selection_failed = True
        picked = [
            (k, c)
            for k, c in tasks
            if any(matches_filter(c.dir, {m}) for m in args.mods)
        ]
    else:
        parser.print_help()
        return 0
    allow_write = args.sync or args.interactive
    # --changed 只读，列出变更供人工核对，不写文件也不判失败
    check_only = not (allow_write or args.accept_source or args.changed)
    failed = False
    for kind, cfg in picked:
        failed = (
            process_task(
                kind,
                cfg,
                os.path.join(root_dir, cfg.dir),
                check_only,
                args.interactive,
                accept_source=args.accept_source,
                allow_write=allow_write,
                show_changed=args.changed,
                assume_yes=args.yes,
            )
            or failed
        )
    return 1 if failed or selection_failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
