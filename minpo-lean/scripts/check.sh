#!/usr/bin/env bash
# Full check for minpo-lean: build with warnings as errors, scan for forbidden
# constructs, then run the mutation check. Exit 0 only if all three pass.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo "== build (warnings are errors) =="
lake build --wfail

echo "== forbidden constructs =="
if grep -rnE '\bsorry\b|native_decide|^\s*axiom\s|\bunsafe\b' \
    Minpo MinpoTest Minpo.lean MinpoTest.lean; then
  echo "forbidden construct found (see lines above)" >&2
  exit 1
fi
echo "none"

echo "== Decide.lean must not import Rules.lean =="
if grep -nE '^import +Minpo\.(Rules|Agreement|Effect|Requirements|ThirdParty)\b' Minpo/Decide.lean; then
  echo "Minpo/Decide.lean must stay independent of the rules" >&2
  exit 1
fi
echo "ok"

echo "== mutation check =="
python3 scripts/mutation_check.py

echo "== mutation check self-test =="
./scripts/selftest_mutation_check.sh
