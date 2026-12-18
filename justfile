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
# Every file added or modified since this commit must pass `just lint`.
lint_baseline := "318425c"

# List the recipes
default:
    @just --list --unsorted

# Print the files that `lint` checks by default: added or modified since lint_baseline, committed or not
changed:
    #!/usr/bin/env bash
    set -euo pipefail
    { git diff --name-only --diff-filter=AM {{ lint_baseline }}^ -- '{{ pkg }}/*.py' '{{ pkg }}/**/*.py'
      git ls-files --others --exclude-standard -- '{{ pkg }}' | grep '\.py$' || true
    } | sort -u | while IFS= read -r f; do [ -f "$f" ] && printf '%s\n' "$f"; done

# Run every checker (ruff, ruff format, pyright, pylint, complexipy) on files, default `just changed`.
# Prints one line per checker and, for a failing one, only its findings.
lint *files:
    #!/usr/bin/env bash
    set -uo pipefail
    command -v uvx >/dev/null || { echo "uvx is not on PATH; install uv (https://docs.astral.sh/uv/)." >&2; exit 1; }
    files=("$@")
    if [ ${#files[@]} -eq 0 ]; then
      while IFS= read -r f; do files+=("$f"); done < <(just changed)
    fi
    [ ${#files[@]} -eq 0 ] && { echo "No files to lint."; exit 0; }
    failed=()
    run() {  # run <name> <findings filter> <command...>
      local name=$1 filter=$2 out; shift 2
      if out="$("$@" 2>&1)"; then echo "ok    $name"; return; fi
      echo "FAIL  $name"
      printf '%s\n' "$out" | eval "$filter" | sed "s#^ *$PWD/##; s#^#      #" | head -20
      failed+=("$name")
    }
    run "ruff check"  "grep -E ':[0-9]+:[0-9]+: '"   uvx {{ ruff }} check --output-format concise -q "${files[@]}"
    run "ruff format" "grep -E '^ *--> ' | sed 's/^ *--> //'" uvx {{ ruff }} format --check "${files[@]}"
    run "pyright"     "grep -E ' - (error|warning)'" uvx {{ pyright }} --pythonpath "$(command -v {{ py }})" "${files[@]}"
    run "pylint"      "grep -E ': [A-Z][0-9]{4}: '"  uvx {{ pylint }} "${files[@]}"
    run "complexipy"  "grep -E '^session_index|FAILED' | grep -B1 FAILED | grep -v '^--'" uvx {{ complexipy }} --failed "${files[@]}"
    if [ ${#failed[@]} -gt 0 ]; then
      echo "${#failed[@]} checker(s) failed on ${#files[@]} file(s). 'just fix <file>' applies ruff's safe fixes and formatting." >&2
      exit 1
    fi
    echo "All checkers passed on ${#files[@]} file(s)."

# Apply ruff's formatter and safe fixes to files, default `just changed`
fix *files:
    #!/usr/bin/env bash
    set -euo pipefail
    files=("$@")
    if [ ${#files[@]} -eq 0 ]; then
      while IFS= read -r f; do files+=("$f"); done < <(just changed)
    fi
    [ ${#files[@]} -eq 0 ] && { echo "No files to fix."; exit 0; }
    uvx {{ ruff }} check --fix "${files[@]}" || true
    uvx {{ ruff }} format "${files[@]}"

# Run the local Stop-hook test gate by hand
gate:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -f .claude/scripts/test-gate.sh ] || { echo "No .claude/scripts/test-gate.sh on this machine." >&2; exit 1; }
    echo '{}' | bash .claude/scripts/test-gate.sh && echo "Gate passed (or nothing changed since the last green run)."
