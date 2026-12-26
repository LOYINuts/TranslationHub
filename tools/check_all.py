"""一次性本地门禁：lint + 格式 + 自检 + 词典检查 + 同步检查 + 构建 + 校验。

用法：
  uv run tools/check_all.py              # 全部门禁
  uv run tools/check_all.py --self-check # 只跑各脚本的自检
  uv run tools/check_all.py --verbose    # DEBUG 日志

每一步都按 AGENTS.md 的 gate 顺序执行，任一非零退出码即失败。
只使用标准库；子进程直接用当前解释器，保证 uv 环境一致。
"""

import argparse
import logging
import os
import subprocess
import sys

from config import setup_cli_logging

log = logging.getLogger(__name__)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")

SELF_CHECKS = (
    ("locale_utils.py", "--self-check"),
    ("sync_translation.py", "--self-check"),
    ("build_all.py", "--self-check"),
    ("verify_translation.py", "--self-check"),
    ("package.py", "--self-check"),
)

GATE = (
    ("sync_translation.py", "--all", "--check"),
    ("build_all.py",),
    ("verify_translation.py",),
    ("package.py", "--all", "--list"),
)

# 检查空目录的根：移动文件后父目录常留下空壳，git 不跟踪空目录所以
# git status 看不到，只能主动扫
STRUCTURE_ROOTS = (
    "menu_translation",
    "esp_translation",
    "custom_fomod",
    "descriptionmods",
    "dialogue_mod_translation",
)

SKIP_DIRS = {"__pycache__", ".git", ".venv"}


def _subtree_has_file(dirpath: str) -> bool:
    """子树（含自身）里是否存在任何文件。"""
    for _root, dirnames, filenames in os.walk(dirpath):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        if filenames:
            return True
    return False


def empty_dirs() -> list[str]:
    """返回子树里没有任何文件的目录。

    只报最外层：父目录已经无用，删它就连带带走了整棵子树，不再重复报子目录。
    """
    found = []
    for root in STRUCTURE_ROOTS:
        base = os.path.join(ROOT, root)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            if filenames or _subtree_has_file(dirpath):
                continue
            found.append(os.path.relpath(dirpath, ROOT).replace("\\", "/"))
            dirnames[:] = []  # 整个子树都无用，不再往下走
    return sorted(found)


def run_ruff(*args: str) -> int:
    """Run ruff with the current interpreter; command line checks stay in one place."""
    return subprocess.run(
        [sys.executable, "-m", "ruff", *args], cwd=ROOT, check=False
    ).returncode


def check_structure() -> int:
    """探测无用空目录，退出码非零即失败。"""
    found = empty_dirs()
    if not found:
        log.info("目录结构检查通过：无空目录")
        return 0
    log.error("发现 %d 个空目录，删掉再提交：", len(found))
    for path in found:
        log.error("  %s", path)
    return 1


def run(script: str, *args: str, verbose: bool = False) -> int:
    """Run one project CLI with the current interpreter. Return its exit code."""
    command = [sys.executable, os.path.join(TOOLS, script), *args]
    if verbose:
        command.append("--verbose")
    log.info(
        "uv run tools/%s",
        " ".join((script, *args, *(["--verbose"] if verbose else []))),
    )
    result = subprocess.run(command, cwd=ROOT, check=False)
    if result.returncode != 0:
        log.error("%s %s -> exit %d", script, " ".join(args), result.returncode)
    return result.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="运行全部本地门禁：自检 → sync → build → verify"
    )
    parser.add_argument("--self-check", action="store_true", help="只运行脚本自检")
    parser.add_argument("--verbose", "-v", action="store_true", help="显示详细日志")
    args = parser.parse_args(argv)
    setup_cli_logging(verbose=args.verbose)

    steps = [("__lint__",), ("__format__",), ("__structure__",)]
    steps += list(SELF_CHECKS)
    if not args.self_check:
        steps += list(GATE)

    for step in steps:
        if step == ("__lint__",):
            # ruff 是 dev 依赖，版本锁在 uv.lock，规则集随版本变化需重跑 --fix
            code = run_ruff("check", ".")
        elif step == ("__format__",):
            code = run_ruff("format", "--check", ".")
        elif step == ("__structure__",):
            code = check_structure()
        else:
            code = run(*step, verbose=args.verbose)
        if code != 0:
            return code
    log.info("全部门禁通过（%d 步）", len(steps))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
