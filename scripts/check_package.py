#!/usr/bin/env python3
"""Check finished packages before they are published.

Each wheel holds one compiled file, built for that wheel's Python version, and only Gravel's own
folders. No package holds the same file twice or a leftover copy such as "index 2.js". The source
package holds no compiled files.

Usage:
    python scripts/check_package.py PACKAGE_OR_FOLDER [...]

Exits with 1 and lists what it found if any package fails. Standard library only.
"""

import hashlib
import re
import sys
import tarfile
import zipfile
from collections import defaultdict
from pathlib import Path

COMPILED = (".so", ".pyd", ".dll", ".dylib")
COPY_NAME = re.compile(r" (\d+|copy( \d+)?)(\.[^/]*)?$")


def read_files(package: Path) -> dict[str, bytes]:
    """Every file in the package, by its path inside it."""
    if package.suffix == ".whl":
        with zipfile.ZipFile(package) as z:
            return {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
    with tarfile.open(package) as t:
        return {m.name: t.extractfile(m).read() for m in t.getmembers() if m.isfile()}


def check_wheel(name: str, files: dict[str, bytes]) -> list[str]:
    """Problems found in one wheel."""
    problems = []
    distribution, version, python_tag = name.split("-")[:3]
    expected = {"gravel", f"{distribution}.libs", f"{distribution}-{version}.dist-info"}
    for folder in sorted({path.split("/")[0] for path in files} - expected):
        problems.append(f"unexpected top-level entry: {folder}")

    modules = sorted(p for p in files if re.match(r"_gravel\..*(so|pyd)$", p.split("/")[-1]))
    number = python_tag.removeprefix("cp")
    wanted = re.compile(rf"gravel/_gravel\.(cpython-{number}-|cp{number}-)[^/]*$")
    for path in modules:
        if not wanted.match(path):
            problems.append(f"compiled file that does not belong: {path}")
    if not any(wanted.match(path) for path in modules):
        problems.append(f"no compiled file for {python_tag}")

    same = defaultdict(list)
    for path, content in files.items():
        if content:
            same[hashlib.sha256(content).digest()].append(path)
    for paths in same.values():
        if len(paths) > 1:
            problems.append("same file more than once: " + ", ".join(sorted(paths)))
    return problems


def check(package: Path) -> list[str]:
    """Problems found in one package."""
    files = read_files(package)
    if package.suffix == ".whl":
        problems = check_wheel(package.name, files)
    else:
        problems = [f"compiled file: {p}" for p in sorted(files) if p.endswith(COMPILED)]
    return problems + [f"leftover copy: {p}" for p in sorted(files) if COPY_NAME.search(p)]


def main(arguments: list[str]) -> int:
    packages = []
    for argument in map(Path, arguments):
        if argument.is_dir():
            packages += sorted([*argument.glob("*.whl"), *argument.glob("*.tar.gz")])
        else:
            packages.append(argument)
    if not packages:
        print("No packages to check.")
        return 1
    failed = False
    for package in packages:
        problems = check(package)
        failed = failed or bool(problems)
        size = package.stat().st_size / 1e6
        print(f"{'FAIL' if problems else 'ok  '} {package.name} ({size:.1f} MB)")
        for problem in problems:
            print(f"     {problem}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
