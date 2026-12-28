"""模组配置加载和数据类定义。"""

import os
import tomllib
from dataclasses import dataclass, field

from locale_utils import WRITE_ENCODINGS


def normalize_package(value) -> list[str]:
    """把 package 配置统一成字符串列表。

    TOML 里可以写单个字符串或字符串数组，两种都接受。
    """
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    return [str(item) for item in value]


def normalize_assets(mod_dir: str, value) -> list[str]:
    """把 assets 配置统一成相对模组目录的路径列表。

    assets 是不经译文替换、原样打包进 dist 的附件（字体、图片等），
    所以只接受模组目录内的相对路径，且不允许 `..` 逃出目录。
    """
    paths = normalize_package(value)
    for path in paths:
        norm = path.replace("\\", "/")
        if (
            os.path.isabs(path)
            or norm.startswith("/")
            or norm in ("", ".")
            or ".." in norm.split("/")
        ):
            raise ValueError(f"{mod_dir}: assets 必须是模组目录内的相对路径: {path!r}")
    return [path.replace("\\", "/") for path in paths]


def setup_cli_logging(verbose: bool = False) -> None:
    """Logging spec: one UTF-8 stdout handler, INFO default, DEBUG on --verbose.

    Use `log = logging.getLogger(__name__)` in each CLI.
    `print` is for tables, summaries, and prompts only.
    Never log translation values. Exit code is the gate signal."""
    import logging
    import sys

    from locale_utils import force_utf8_stdout

    force_utf8_stdout()
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
        force=True,
    )


def _reject_source_overwrite(mod_dir: str, source: str, output: str) -> None:
    """构建先读源再写产物，两者同路径会静默覆盖英文源。"""
    if os.path.normcase(source) == os.path.normcase(output):
        raise ValueError(
            f"{mod_dir}: output 与 source 相同（{source}），构建会覆盖英文源"
        )


@dataclass
class ModConfig:
    """行分隔文件模组配置（TXT/INI）。"""

    dir: str
    source: str
    output: str
    sep: str | None = "\t"
    encoding: str = "utf16-le-bom"
    output_sep: str | None = None
    value_field: int = 1
    trim_trailing_fields: bool = False
    # 打包落点：产物要复制到哪些游戏路径（相对打包根目录）
    package: list[str] = field(default_factory=list)
    # 原样进包的静态资源（相对模组目录，落点同路径）
    assets: list[str] = field(default_factory=list)

    def __post_init__(self):
        if self.output_sep is None:
            self.output_sep = self.sep if self.sep is not None else "\t"
        _reject_source_overwrite(self.dir, self.source, self.output)


@dataclass
class ModJson:
    """JSON 文件模组配置。"""

    dir: str
    source: str
    output: str = ""
    translation_section: str | None = None
    package: list[str] = field(default_factory=list)
    assets: list[str] = field(default_factory=list)

    def __post_init__(self):
        if not self.output:
            base, ext = os.path.splitext(self.source)
            self.output = f"{base}_zh{ext}"
        _reject_source_overwrite(self.dir, self.source, self.output)


@dataclass
class ModQt:
    """Qt Linguist TS translation configuration."""

    dir: str
    source: str
    output: str
    qm: str = ""
    package: list[str] = field(default_factory=list)
    assets: list[str] = field(default_factory=list)

    def __post_init__(self):
        _reject_source_overwrite(self.dir, self.source, self.output)


def matches_filter(mod_dir: str, filters) -> bool:
    """No filter = all. Accept full path or basename."""
    if not filters:
        return True
    norm = mod_dir.replace("\\", "/").lower()
    base = os.path.basename(norm)
    for value in filters:
        want = value.replace("\\", "/").rstrip("/").lower()
        if norm == want or base == want:
            return True
    return False


def repo_root() -> str:
    # 工具都在 tools/ 下，仓库根是其上一级
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def archive_root_from_mods_toml(root: str | None = None) -> str | None:
    """发布包目录：只取 mods.toml 的 [upstream] archive_root，没配返回 None。"""
    toml_path = os.path.join(root or repo_root(), "mods.toml")
    with open(toml_path, "rb") as file:
        data = tomllib.load(file)
    return data.get("upstream", {}).get("archive_root") or None


def fomod_archive_path(output_fomod: str, root: str | None = None) -> str | None:
    """FOMOD 发布包落点：<archive_root>/<FOMOD 目录名>.7z；没配 archive_root 返回 None。

    FOMOD 工作目录（manifest 的 output_fomod）仍在 F:/archive/FOMOD 下，
    发布用的 7z 统一放到 mods.toml 的 archive_root。
    """
    publish_root = archive_root_from_mods_toml(root)
    if not publish_root:
        return None
    name = os.path.basename(output_fomod.rstrip("/\\"))
    return os.path.join(publish_root, f"{name}.7z")


def load_repo_configs(root: str | None = None):
    root = root or repo_root()
    return load_configs_from_toml(os.path.join(root, "mods.toml"))


def load_configs_from_toml(
    toml_path: str,
) -> tuple[list[ModConfig], list[ModJson], list[ModQt]]:
    """从 TOML 文件加载模组配置。"""
    with open(toml_path, "rb") as f:
        data = tomllib.load(f)

    line_configs = []
    for idx, item in enumerate(data.get("line", [])):
        # Validate required fields
        if "dir" not in item:
            raise ValueError(f"line[{idx}]: missing required field 'dir'")
        if "source" not in item:
            raise ValueError(f"line[{idx}]: missing required field 'source'")
        if "output" not in item:
            raise ValueError(f"line[{idx}]: missing required field 'output'")

        encoding = item.get("encoding", "utf16-le-bom")
        if encoding not in WRITE_ENCODINGS:
            raise ValueError(
                f"line[{idx}] {item['dir']}: 不支持的 encoding {encoding!r}，"
                f"可用：{', '.join(WRITE_ENCODINGS)}"
            )

        sep = item.get("sep", "\t")
        if sep == "":  # 空字符串表示 None（任意空白）
            sep = None
        cfg = ModConfig(
            dir=item["dir"],
            source=item["source"],
            output=item["output"],
            sep=sep,
            encoding=encoding,
            output_sep=item.get("output_sep"),
            value_field=item.get("value_field", 1),
            trim_trailing_fields=item.get("trim_trailing_fields", False),
            package=normalize_package(item.get("package")),
            assets=normalize_assets(item["dir"], item.get("assets")),
        )
        line_configs.append(cfg)
    json_configs = []
    for idx, item in enumerate(data.get("json", [])):
        # Validate required fields
        if "dir" not in item:
            raise ValueError(f"json[{idx}]: missing required field 'dir'")
        if "source" not in item:
            raise ValueError(f"json[{idx}]: missing required field 'source'")

        cfg = ModJson(
            dir=item["dir"],
            source=item["source"],
            output=item.get("output", ""),
            translation_section=item.get("translation_section"),
            package=normalize_package(item.get("package")),
            assets=normalize_assets(item["dir"], item.get("assets")),
        )
        json_configs.append(cfg)
    qt_configs = []
    for idx, item in enumerate(data.get("qt", [])):
        for name in ("dir", "source", "output"):
            if name not in item:
                raise ValueError(f"qt[{idx}]: missing required field '{name}'")
        qt_configs.append(
            ModQt(
                dir=item["dir"],
                source=item["source"],
                output=item["output"],
                qm=item.get("qm", ""),
                package=normalize_package(item.get("package")),
                assets=normalize_assets(item["dir"], item.get("assets")),
            )
        )
    return line_configs, json_configs, qt_configs
