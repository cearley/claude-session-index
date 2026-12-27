# Local commands for the code-quality checkers. `just` lists them.
# Tool versions live here only: .claude/scripts/test-gate.sh reads them with `just --evaluate`.

set shell := ["bash", "-euo", "pipefail", "-c"]
set positional-arguments

py := env("GATE_PYTHON", "python3")
ruff := "ruff@0.17.6"
pyright := "pyright@1.1.414"
pylint := "pylint@4.1.4"
complexipy := "complexipy@9.0.0"

pkg := "session_index"

# List the recipes
default:
    @just --list --unsorted

# Fails only on findings lint-baseline.json doesn't record (complexipy: a function newly over the
# threshold, or scoring higher than recorded), and on any ruff format difference.
# Run every checker on the package, or on files; fail on new findings (--all: print recorded ones too)
lint *args:
    #!/usr/bin/env bash
    set -uo pipefail
    show_all=""; files=()
    for a in "$@"; do if [ "$a" = --all ]; then show_all=--all; else files+=("$a"); fi; done
    [ ${#files[@]} -eq 0 ] && files=({{ pkg }})
    out="$(mktemp -d)"; trap 'rm -rf "$out"' EXIT
    {{ just_executable() }} _lint-json "$out" "${files[@]}" || exit 2
    status=0
    if fmt="$(uvx {{ ruff }} format --check "${files[@]}" 2>&1)"; then echo "ok    ruff format"; else
      echo "FAIL  ruff format"; status=1
      # ruff names each file on a "--> path" line; print everything if it reported something else (an error)
      names="$(printf '%s\n' "$fmt" | grep -E '^ *--> ' | sed 's/^ *--> //')"
      printf '%s\n' "${names:-$fmt}" | head -20 | sed 's/^/      /'
    fi
    {{ py }} scripts/lint_ratchet.py check ${show_all:+"$show_all"} --ruff "$out/ruff.json" --pyright "$out/pyright.json" \
      --pylint "$out/pylint.json" --complexipy "$out/complexipy.json" || status=$?
    if [ "$status" -ne 0 ]; then
      echo "Lint failed. 'just fix <file>' applies ruff's safe fixes and formatting; 'just lint --all' shows recorded findings too." >&2
      exit "$status"
    fi
    echo "No new findings."

# Refuses to add an entry or raise a count or score unless given --allow-growth.
# Rewrite lint-baseline.json from the whole package
lint-baseline *flags:
    #!/usr/bin/env bash
    set -uo pipefail
    out="$(mktemp -d)"; trap 'rm -rf "$out"' EXIT
    {{ just_executable() }} _lint-json "$out" {{ pkg }} || exit 2
    {{ py }} scripts/lint_ratchet.py baseline "$@" --ruff "$out/ruff.json" --pyright "$out/pyright.json" \
      --pylint "$out/pylint.json" --complexipy "$out/complexipy.json"

# The checkers' own exit codes are ignored: the ratchet judges their output.
# Write each checker's JSON output for files into dir
[private]
_lint-json dir *files:
    #!/usr/bin/env bash
    set -uo pipefail
    command -v uvx >/dev/null || { echo "uvx is not on PATH; install uv (https://docs.astral.sh/uv/)." >&2; exit 1; }
    dir=$1; shift
    uvx {{ ruff }} check --output-format json -q "$@" > "$dir/ruff.json"
    uvx {{ pyright }} --pythonpath "$(command -v {{ py }})" --outputjson "$@" > "$dir/pyright.json"
    uvx {{ pylint }} --output-format=json "$@" > "$dir/pylint.json"
    uvx {{ complexipy }} --quiet --output-format json --output "$dir/complexipy.json" "$@" > /dev/null
    exit 0

# Apply ruff's formatter and safe fixes to files, default the whole package
fix *files:
    #!/usr/bin/env bash
    set -euo pipefail
    files=("$@")
    [ ${#files[@]} -eq 0 ] && files=({{ pkg }})
    uvx {{ ruff }} check --fix "${files[@]}" || true
    uvx {{ ruff }} format "${files[@]}"

# Run the local Stop-hook test gate by hand
gate:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -f .claude/scripts/test-gate.sh ] || { echo "No .claude/scripts/test-gate.sh on this machine." >&2; exit 1; }
    echo '{}' | bash .claude/scripts/test-gate.sh && echo "Gate passed (or nothing changed since the last green run)."
