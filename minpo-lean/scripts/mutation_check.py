#!/usr/bin/env python3
"""Mutation check: alter one provision at a time and confirm the build breaks.

Two kinds of mutation are tried, each in a temporary copy of the project.

1. One-sided (ONE_SIDED): change a provision in the rules or in the decision
   functions only. The two transcriptions then disagree, so the agreement
   proofs (Minpo/Agreement.lean) must stop compiling.

2. Shared misreading (MISREADINGS): the agreement proofs cannot notice a
   misreading made the same way in both transcriptions. To simulate one, the
   agreement proofs are stubbed out and the decision functions are changed;
   every theorem and case that goes through the agreement then sees the wrong
   reading. A theorem or a textbook case downstream of the agreement must
   stop compiling. A survivor here means nothing pins that detail of the statute.

Run from the project root:  python3 scripts/mutation_check.py

Exit codes: 0 every mutation was caught, 1 a mutation survived,
2 the script could not do its job (a baseline build fails, the toolchain is
missing, a build dies without a Lean error in this project, or a mutation's
target text is not found exactly once).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STRICT_BUILD = ["lake", "build", "--wfail"]
# The stubbed agreement proofs produce "declaration uses sorry" warnings, so the
# shared-misreading builds cannot treat warnings as errors.
LENIENT_BUILD = ["lake", "build"]

AGREEMENT = "Minpo/Agreement.lean"
DECIDE = "Minpo/Decide.lean"
RULES = "Minpo/Rules.lean"

# "error: Minpo/Effect.lean:12:3: ..." -> "Minpo/Effect.lean"
LEAN_ERROR = re.compile(r"^error: ((?:Minpo|MinpoTest)[\w/.]*\.lean):\d+:\d+", re.MULTILINE)


class ScriptError(Exception):
    """The check could not be carried out; says nothing about the mutations."""


@dataclass(frozen=True)
class Mutation:
    name: str
    file: str
    old: str
    new: str


ONE_SIDED = [
    # 96条3項から「過失がない」を落とす（善意だけで保護される、と書き換える）
    Mutation(
        name="art96-3-drop-negligence",
        file=RULES,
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
        file=RULES,
        old="      f.«能力» ≠ .«行為能力者» → f.«詐術» = true → «取消阻却» f .«制限行為能力»",
        new="      f.«能力» = .«未成年者» → f.«詐術» = true → «取消阻却» f .«制限行為能力»",
    ),
    # 9条ただし書（日常生活に関する行為）を、未成年者を含むすべての制限行為能力者に広げる
    Mutation(
        name="art9-proviso-all-classes",
        file=RULES,
        old="      f.«能力» = .«成年被後見人» → f.«日常生活行為» = true → «取消阻却» f .«制限行為能力»",
        new="      f.«能力» ≠ .«行為能力者» → f.«日常生活行為» = true → «取消阻却» f .«制限行為能力»",
    ),
    # 判定関数の側で、93条1項ただし書の要件（相手方が知り、又は知ることができた）を落とす
    Mutation(
        name="art93-1-drop-proviso-condition",
        file=DECIDE,
        old="  | .«心裡留保» => f.«心裡留保» && f.«相手方が真意を知り得た»",
        new="  | .«心裡留保» => f.«心裡留保»",
    ),
]

_HOSA_OLD = (
    "       | .«被保佐人» | .«被補助人» =>\n"
    "           f.«同意を要する行為» && !f.«同意あり» && !f.«日常生活行為»)"
)
_HOSA_KEEP = "       | .«被保佐人» => f.«同意を要する行為» && !f.«同意あり» && !f.«日常生活行為»\n"

MISREADINGS = [
    # 5条1項ただし書（単に権利を得る行為）を読み落とす
    Mutation(
        name="art5-1-drop-proviso",
        file=DECIDE,
        old="!f.«同意あり» && !f.«単に権利を得る» && !f.«処分を許された財産»",
        new="!f.«同意あり» && !f.«処分を許された財産»",
    ),
    # 9条ただし書（日常生活に関する行為）を読み落とす
    Mutation(
        name="art9-drop-proviso",
        file=DECIDE,
        old="       | .«成年被後見人» => !f.«日常生活行為»",
        new="       | .«成年被後見人» => true",
    ),
    # 17条4項が一度も働かない（被補助人の行為は取り消せない、と読む）
    Mutation(
        name="art17-4-never-fires",
        file=DECIDE,
        old=_HOSA_OLD,
        new=_HOSA_KEEP + "       | .«被補助人» => false)",
    ),
    # 被補助人はすべての行為に同意が要る、と読む（17条1項の審判の対象に限られない）
    Mutation(
        name="art17-consent-for-every-act",
        file=DECIDE,
        old=_HOSA_OLD,
        new=_HOSA_KEEP + "       | .«被補助人» => !f.«同意あり» && !f.«日常生活行為»)",
    ),
    # 21条を読み落とす
    Mutation(
        name="art21-dropped",
        file=DECIDE,
        old="      !f.«詐術» &&\n      (match f.«能力» with",
        new="      (match f.«能力» with",
    ),
    # 93条1項ただし書の要件を落とす（心裡留保は常に無効、と読む）
    Mutation(
        name="art93-1-drop-proviso-condition",
        file=DECIDE,
        old="  | .«心裡留保» => f.«心裡留保» && f.«相手方が真意を知り得た»",
        new="  | .«心裡留保» => f.«心裡留保»",
    ),
    # 93条2項に「過失がない」を足す
    Mutation(
        name="art93-2-require-no-negligence",
        file=DECIDE,
        old="  | .«無効» .«心裡留保» => «無効か» f .«心裡留保» && t.«善意»",
        new="  | .«無効» .«心裡留保» => «無効か» f .«心裡留保» && t.«善意» && t.«無過失»",
    ),
    # 93条2項から「善意」を落とす
    Mutation(
        name="art93-2-drop-good-faith",
        file=DECIDE,
        old="  | .«無効» .«心裡留保» => «無効か» f .«心裡留保» && t.«善意»",
        new="  | .«無効» .«心裡留保» => «無効か» f .«心裡留保»",
    ),
    # 93条2項で、無効が成立していることを要求しない
    Mutation(
        name="art93-2-drop-ground",
        file=DECIDE,
        old="  | .«無効» .«心裡留保» => «無効か» f .«心裡留保» && t.«善意»",
        new="  | .«無効» .«心裡留保» => t.«善意»",
    ),
    # 94条2項で、無効が成立していることを要求しない
    Mutation(
        name="art94-2-drop-ground",
        file=DECIDE,
        old="  | .«無効» .«虚偽表示» => «無効か» f .«虚偽表示» && t.«善意»",
        new="  | .«無効» .«虚偽表示» => t.«善意»",
    ),
    # 95条3項（表意者の重過失）を読み落とす
    Mutation(
        name="art95-3-dropped",
        file=DECIDE,
        old="      (!f.«表意者重過失» || f.«相手方が錯誤につき悪意重過失» || f.«共通錯誤»)",
        new="      true",
    ),
    # 95条4項から「過失がない」を落とす
    Mutation(
        name="art95-4-drop-negligence",
        file=DECIDE,
        old="  | .«取消» .«錯誤» => «取消可能か» f .«錯誤» && t.«善意» && t.«無過失»",
        new="  | .«取消» .«錯誤» => «取消可能か» f .«錯誤» && t.«善意»",
    ),
    # 95条4項で、取消事由が成立していることを要求しない
    Mutation(
        name="art95-4-drop-ground",
        file=DECIDE,
        old="  | .«取消» .«錯誤» => «取消可能か» f .«錯誤» && t.«善意» && t.«無過失»",
        new="  | .«取消» .«錯誤» => t.«善意» && t.«無過失»",
    ),
    # 96条2項の限定を落とす（第三者の詐欺は常に取り消せる、と読む）
    Mutation(
        name="art96-2-drop-knowledge",
        file=DECIDE,
        old="       | .«第三者» => f.«相手方が詐欺を知り得た»)",
        new="       | .«第三者» => true)",
    ),
    # 96条3項から「過失がない」を落とす
    Mutation(
        name="art96-3-drop-negligence",
        file=DECIDE,
        old="  | .«取消» .«詐欺» => «取消可能か» f .«詐欺» && t.«善意» && t.«無過失»",
        new="  | .«取消» .«詐欺» => «取消可能か» f .«詐欺» && t.«善意»",
    ),
]


def copy_project(src: Path, dest: Path, *, with_build: bool) -> None:
    ignore = None if with_build else shutil.ignore_patterns(".lake")
    shutil.copytree(src, dest, ignore=ignore)


def build(project: Path, command: list[str]) -> tuple[bool, list[str]]:
    """Build; return (succeeded, files of this project that have a Lean error).

    A failed build with no Lean error in this project (killed process, broken
    toolchain) proves nothing about a mutation, so it raises ScriptError.
    """
    try:
        result = subprocess.run(command, cwd=project, capture_output=True, text=True)
    except OSError as exc:
        raise ScriptError(f"cannot run {' '.join(command)}: {exc}") from exc
    if result.returncode == 0:
        return True, []
    files = LEAN_ERROR.findall(result.stdout + result.stderr)
    if not files:
        raise ScriptError(
            f"{' '.join(command)} exited {result.returncode} in {project.name} "
            "without a Lean error in this project"
        )
    return False, files


def apply(project: Path, m: Mutation) -> None:
    target = project / m.file
    if not target.is_file():
        raise ScriptError(f"{m.name}: file not found: {m.file}")
    text = target.read_text(encoding="utf-8")
    count = text.count(m.old)
    if count != 1:
        raise ScriptError(f"{m.name}: target text found {count} times in {m.file} (need exactly 1)")
    target.write_text(text.replace(m.old, m.new), encoding="utf-8")


def stub_agreement(project: Path) -> None:
    """Replace the three agreement proofs with `sorry` and drop the axiom guard."""
    target = project / AGREEMENT
    text = target.read_text(encoding="utf-8")
    stubbed, count = re.subn(
        r"(^theorem .*?:= by\n).*?(?=\n\n/--|\n\nend Minpo)",
        r"\1  sorry",
        text,
        flags=re.DOTALL | re.MULTILINE,
    )
    if count != 3:
        raise ScriptError(f"expected 3 agreement theorems in {AGREEMENT}, stubbed {count}")
    target.write_text(stubbed, encoding="utf-8")
    # The axiom guard would (rightly) reject the stubbed proofs; leave it out.
    (project / "MinpoTest.lean").write_text("import MinpoTest.Cases\n", encoding="utf-8")


def run_group(
    title: str,
    mutations: list[Mutation],
    baseline: Path,
    workdir: Path,
    command: list[str],
    must_fail_outside: set[str],
) -> list[str]:
    """Try each mutation on a copy of `baseline`; return the names that survived."""
    print(f"-- {title} --")
    survived = []
    for i, m in enumerate(mutations):
        work = workdir / f"{baseline.name}-m{i}"
        copy_project(baseline, work, with_build=True)
        apply(work, m)
        ok, files = build(work, command)
        relevant = [f for f in files if f not in must_fail_outside]
        if ok:
            print(f"SURVIVED  {m.name}")
            survived.append(m.name)
        elif not relevant:
            raise ScriptError(
                f"{m.name}: the build broke only in {', '.join(sorted(set(files)))}; "
                "the mutation text is probably malformed"
            )
        else:
            print(f"CAUGHT    {m.name}  ({', '.join(sorted(set(relevant)))})")
    return survived


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="minpo-mutation-") as tmp:
        workdir = Path(tmp)

        strict = workdir / "strict"
        copy_project(ROOT, strict, with_build=False)
        ok, files = build(strict, STRICT_BUILD)
        if not ok:
            raise ScriptError(f"baseline build failed in {', '.join(sorted(set(files)))}")

        stubbed = workdir / "stubbed"
        copy_project(strict, stubbed, with_build=True)
        stub_agreement(stubbed)
        ok, files = build(stubbed, LENIENT_BUILD)
        if not ok:
            raise ScriptError(
                f"baseline with stubbed agreement failed in {', '.join(sorted(set(files)))}"
            )

        survived = run_group(
            "one-sided: the agreement proofs must break",
            ONE_SIDED,
            strict,
            workdir,
            STRICT_BUILD,
            must_fail_outside=set(),
        )
        survived += run_group(
            "shared misreading: a theorem or case downstream of the agreement must break",
            MISREADINGS,
            stubbed,
            workdir,
            LENIENT_BUILD,
            must_fail_outside={AGREEMENT, DECIDE},
        )

    total = len(ONE_SIDED) + len(MISREADINGS)
    if survived:
        print(
            f"{len(survived)} of {total} mutation(s) survived: {', '.join(survived)}",
            file=sys.stderr,
        )
        return 1
    print(f"all {total} mutations caught")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ScriptError as exc:
        print(f"mutation check could not run: {exc}", file=sys.stderr)
        sys.exit(2)
