# AGENTS.md — minpo-lean

Project-specific rules only. The workspace guide is `../AGENTS.md`.

- **Identifiers are Japanese, in guillemets** (`«無効事由»`). This is a deliberate
  exception to the workspace rule "identifiers are English" (user decision,
  2026-12-09): legal terms of art are kept as the statute writes them. Lean 4.36
  rejects bare CJK identifiers, so the guillemets are required. Local hypothesis
  names inside proofs, file names and module names stay ASCII. Commit messages
  stay English.
- **`Minpo/Decide.lean` must not import `Minpo/Rules.lean`** or any theorem
  module. The decision functions are a second, independent transcription of the
  statute; `Minpo/Agreement.lean` proves the two agree.
- **Never weaken a theorem statement to make it pass.** If a proof fails, the
  two transcriptions disagree or a rule is wrong: find the fact pattern, check
  `statute/minpo-excerpt.md`, and fix the side that misreads the statute.
- **No `sorry`, `axiom`, `native_decide` or `unsafe`** under `Minpo/` or `MinpoTest/`.
- **Statute text is copied verbatim from the e‑Gov API**, never from memory.
  Record the law ID, revision and fetch date in `statute/minpo-excerpt.md`.
- **Every interpretive choice goes in `docs/assumptions.md`.** Do not add case
  law or doctrine silently.
- **Run `./scripts/check.sh` before claiming the work is done.** When you add or
  change a rule, add a mutation for it in `scripts/mutation_check.py`.
