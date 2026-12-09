#!/usr/bin/env python3
"""Mutation check: alter one rule at a time and confirm the build breaks.

Each mutation changes the meaning of a single provision (in the rules or in the
decision functions) while keeping the code well-formed. If the project still
builds, no theorem or test case depends on that detail.

Run from the project root:  python3 scripts/mutation_check.py

Exit codes: 0 every mutation was caught, 1 a mutation survived,
2 the script could not do its job (baseline build fails, or a mutation's
target text is not found exactly once).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ["lake", "build", "--wfail"]


@dataclass(frozen=True)
class Mutation:
    name: str
    file: str
    old: str
    new: str


MUTATIONS = [
    # 96条3項から「過失がない」を落とす（善意だけで保護される、と書き換える）
    Mutation(
        name="art96-3-drop-negligence",
        file="Minpo/Rules.lean",
        old=(
            "      «取消事由» f .«詐欺» → t.«善意» = true → t.«無過失» = true →\n"
            "      «対抗不可» f (.«取消» .«詐欺») t"
        ),
        new=(
            "      «取消事由» f .«詐欺» → t.«善意» = true → t.«善意» = true →\n"
            "      «対抗不可» f (.«取消» .«詐欺») t"
        ),
    ),
    # 21条を未成年者だけに効く規定にする
    Mutation(
        name="art21-minors-only",
        file="Minpo/Rules.lean",
        old="      f.«能力» ≠ .«行為能力者» → f.«詐術» = true → «取消阻却» f .«制限行為能力»",
        new="      f.«能力» = .«未成年者» → f.«詐術» = true → «取消阻却» f .«制限行為能力»",
    ),
    # 9条ただし書（日常生活に関する行為）を、未成年者を含むすべての制限行為能力者に広げる
    Mutation(
        name="art9-proviso-all-classes",
        file="Minpo/Rules.lean",
        old="      f.«能力» = .«成年被後見人» → f.«日常生活行為» = true → «取消阻却» f .«制限行為能力»",
        new="      f.«能力» ≠ .«行為能力者» → f.«日常生活行為» = true → «取消阻却» f .«制限行為能力»",
    ),
    # 判定関数の側で、93条1項ただし書の要件（相手方が知り、又は知ることができた）を落とす
    Mutation(
        name="art93-drop-proviso-condition",
        file="Minpo/Decide.lean",
        old="  | .«心裡留保» => f.«心裡留保» && f.«相手方が真意を知り得た»",
        new="  | .«心裡留保» => f.«心裡留保»",
    ),
]


def copy_project(dest: Path) -> None:
    shutil.copytree(ROOT, dest, ignore=shutil.ignore_patterns(".lake"))


def build(project: Path) -> tuple[bool, str]:
    """Build the project; return (succeeded, first error line of the output)."""
    result = subprocess.run(BUILD, cwd=project, capture_output=True, text=True)
    output = result.stdout + result.stderr
    first_error = next((ln for ln in output.splitlines() if ln.startswith("error:")), "")
    return result.returncode == 0, first_error


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="minpo-mutation-") as tmp:
        base = Path(tmp) / "baseline"
        copy_project(base)
        ok, first_error = build(base)
        if not ok:
            print(
                f"baseline build failed; cannot judge mutations\n  {first_error}", file=sys.stderr
            )
            return 2

        survived = []
        for i, m in enumerate(MUTATIONS):
            work = Path(tmp) / f"m{i}"
            copy_project(work)
            target = work / m.file
            if not target.is_file():
                print(f"{m.name}: file not found: {m.file}", file=sys.stderr)
                return 2
            text = target.read_text(encoding="utf-8")
            count = text.count(m.old)
            if count != 1:
                print(
                    f"{m.name}: target text found {count} times in {m.file} (need exactly 1)",
                    file=sys.stderr,
                )
                return 2
            target.write_text(text.replace(m.old, m.new), encoding="utf-8")
            ok, first_error = build(work)
            if ok:
                print(f"SURVIVED  {m.name}")
                survived.append(m.name)
            else:
                print(f"CAUGHT    {m.name}\n  {first_error}")

    if survived:
        print(f"{len(survived)} mutation(s) survived: {', '.join(survived)}", file=sys.stderr)
        return 1
    print(f"all {len(MUTATIONS)} mutations caught")
    return 0


if __name__ == "__main__":
    sys.exit(main())
