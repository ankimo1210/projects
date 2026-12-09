#!/usr/bin/env bash
# Self-test for mutation_check.py: a build that fails for a reason other than a
# Lean error in this project (killed process, missing toolchain) must be a
# script error (exit 2). It must never be counted as "mutation caught".
set -uo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

real_lake="$(command -v lake)"
py="$(command -v python3)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
fail=0

# 1. Builds that succeed pass through; builds that fail look like a killed
#    process: no output, exit 137.
mkdir "$tmp/fake"
cat > "$tmp/fake/lake" <<EOF
#!/usr/bin/env bash
"$real_lake" "\$@" > "$tmp/lake.out" 2>&1 && { cat "$tmp/lake.out"; exit 0; }
exit 137
EOF
chmod +x "$tmp/fake/lake"
PATH="$tmp/fake:$PATH" "$py" scripts/mutation_check.py > "$tmp/out1" 2>&1
rc=$?
if [ "$rc" -eq 2 ]; then
  echo "ok    killed build is a script error (exit 2)"
else
  echo "FAIL  killed build: exit $rc, want 2"
  sed 's/^/      /' "$tmp/out1"
  fail=1
fi

# 2. No lake on PATH at all.
mkdir "$tmp/empty"
PATH="$tmp/empty" "$py" scripts/mutation_check.py > "$tmp/out2" 2>&1
rc=$?
if [ "$rc" -eq 2 ]; then
  echo "ok    missing lake is a script error (exit 2)"
else
  echo "FAIL  missing lake: exit $rc, want 2"
  tail -3 "$tmp/out2" | sed 's/^/      /'
  fail=1
fi

exit "$fail"
