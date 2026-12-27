#!/usr/bin/env bash
# cli_compare.sh <old-ref> [db] [config]
#
# Runs the `sessions` CLI from <old-ref> (a git worktree) and from the working tree against copies of one
# read-only snapshot of the DB, and diffs their output. Each command runs twice: with the given config, and with
# a copy of it that adds a price table for the two most-used models (so the cost columns show).
#
#   db      the DB to snapshot (default: $SESSION_INDEX_DB, else ~/.session-index/sessions.db); never written
#   config  the config to copy (default: ~/.session-index/config.json; a missing file reads as {})
#
# Session id, env name, client, project and date window in the commands come from the snapshot, the config and
# today's date at run time. The copied config loses its path keys (db_path, topics_dir, projects_dir(s)), and each
# command runs under `env -i`, so neither side can reach the real DB, topics or projects. Prints IDENTICAL or
# DIFFERENT (with the first lines of the diff), and removes its work dir and worktree.
set -u
ref=${1:?usage: cli_compare.sh <old-ref> [db] [config]}
db=${2:-${SESSION_INDEX_DB:-$HOME/.session-index/sessions.db}}
cfg=${3:-$HOME/.session-index/config.json}
repo=$(git -C "$(dirname "$0")" rev-parse --show-toplevel) || exit 1
py=$repo/.venv/bin/python
w=$(mktemp -d)
cleanup() { git -C "$repo" worktree remove --force "$w/old" 2>/dev/null; rm -rf "$w"; git -C "$repo" worktree prune; }
trap cleanup EXIT
git -C "$repo" worktree add -q --detach "$w/old" "$ref" || exit 1

"$py" -I - "$db" "$w/snap.db" <<'PY' || exit 1
import pathlib, sqlite3, sys
src = sqlite3.connect(pathlib.Path(sys.argv[1]).resolve().as_uri() + "?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close()
src.close()
PY
cp "$w/snap.db" "$w/old.db"
cp "$w/snap.db" "$w/new.db"

# Fill the placeholders, and write the plain and priced HOMEs' configs.
mkdir -p "$w/home/.session-index" "$w/priced/.session-index"
vals=$("$py" -I - "$w/snap.db" "$cfg" "$w/home/.session-index/config.json" "$w/priced/.session-index/config.json" "$repo" <<'PY'
import datetime, json, pathlib, shlex, sqlite3, sys
db, cfg_path, plain, priced = sys.argv[1:5]
conn = sqlite3.connect(db)
one = lambda sql: (conn.execute(sql).fetchone() or ("",))[0] or ""
sid = one("select session_id from sessions order by start_time desc limit 1 offset 5")[:8]
envs = [r[0] for r in conn.execute("select source_env from sessions where source_env is not null"
                                   " group by 1 order by count(*) desc")]
env_dir = pathlib.Path((envs[1:] or envs or ["/.claude/projects"])[0]).parent.name
env = env_dir.removeprefix(".claude-") if env_dir != ".claude" else "claude"
models = [r[0] for r in conn.execute("select model from session_models group by model"
                                     " order by sum(input_tokens) desc limit 2")]
p = pathlib.Path(cfg_path)
cfg = json.loads(p.read_text()) if p.exists() else {}
for key in ("db_path", "topics_dir", "projects_dir", "projects_dirs"):
    if isinstance(cfg, dict):
        cfg.pop(key, None)
clients = cfg.get("clients") if isinstance(cfg, dict) else None
client = clients[0] if isinstance(clients, list) and clients and isinstance(clients[0], str) else "none"
pathlib.Path(plain).write_text(json.dumps(cfg))
priced_cfg = dict(cfg) if isinstance(cfg, dict) else {}
priced_cfg["price_table"] = {m: {"input": 3, "output": 15, "cache_write": 3.75, "cache_read": 0.3} for m in models}
pathlib.Path(priced).write_text(json.dumps(priced_cfg))
today = datetime.date.today()
values = {"sid": sid, "env": env, "client": client, "project": pathlib.Path(sys.argv[5]).name,
          "from": (today - datetime.timedelta(days=30)).isoformat(), "to": today.isoformat()}
# Each value is quoted twice: once for this eval, and once more because it is pasted into a command line that
# run() evals again.
for k, v in values.items():
    print(f"q{k}={shlex.quote(shlex.quote(v))}")
PY
) || exit 1
eval "$vals"

cat >"$w/cmds.plain" <<'EOF'
find --week
find --days 30 --tool Bash
find --client @CLIENT@
find --compacted -n 5
find --skill tdd --days 60
find --file cli.py -n 10
find --project . --days 60
recent 15
recent 10 --env @ENV@
recent 10 --include-automated
search "webhook"
search "lint baseline" -n 5
search "ratchet" --mine
search "pyright" --claude -n 5
search "sql loader" --include-automated
analytics
analytics --week
analytics --month --project @PROJECT@
analytics --month --project .
analytics --client @CLIENT@
activity --week
activity --last-week --by project
activity --week --by project,day
activity --from @FROM@ --to @TO@ --project . --by day
activity --from @FROM@ --to @TO@ --by day,project
activity --from @FROM@ --to @TO@ --by day --format json
activity --from @FROM@ --to @TO@ --by project --format json
activity --from @FROM@ --to @TO@ --by day,project --format json
activity --from @FROM@ --to @TO@ --by project,day --format json
activity --from @FROM@ --to @TO@ --by day --format csv
activity --from @FROM@ --to @TO@ --by project --format csv
activity --from @FROM@ --to @TO@ --by day,project --format csv
activity --from @FROM@ --to @TO@ --by day --format md
activity --from @FROM@ --to @TO@ --by project --format md
activity --from @FROM@ --to @TO@ --by day,project --format md
activity --from @FROM@ --to @TO@ --by day --format freshbooks
activity --from @FROM@ --to @TO@ --by project --format freshbooks
activity --from @FROM@ --to @TO@ --by day,project --format freshbooks
cost
cost --by project --month
cost --by day --days 14
cost --by day --week
cost --by env
cost --by model --days 30
friction
friction --by skill --days 30
friction --by project --days 30
friction --by skill
audit first-tool --match basic-memory
audit first-tool --match basic-memory --before-edit --within 5
audit first-tool --match basic-memory --project .
report memory
report memory --days 7 --within 5
resume --project .
resume
tools
tools Bash
skills
skills tdd
files cli.py
files --session @SID@
files --session @SID@ -n 5
context @SID@ -n 3
topics @SID@
stats
archive status
archive verify
doctor format
doctor format --all
EOF
cat >"$w/cmds.priced" <<'EOF'
cost
cost --by project --month
cost --by model --days 30
cost --by env
cost --by day --days 14
analytics
analytics --week
EOF

run() {  # run <code dir> <db> <out dir> <command file> <home>
  local code=$1 db=$2 out=$3 cmds=$4 home=$5 empty i=0 line n
  mkdir -p "$out"
  empty=$(mktemp -d)
  while IFS= read -r line; do
    [ -z "$line" ] && continue
    i=$((i + 1)); n=$(printf %02d $i)
    line=${line//@SID@/$qsid}; line=${line//@ENV@/$qenv}; line=${line//@CLIENT@/$qclient}
    line=${line//@PROJECT@/$qproject}; line=${line//@FROM@/$qfrom}; line=${line//@TO@/$qto}
    eval "set -- $line"
    # -P keeps the cwd (the repo, for `--project .`) off sys.path, so each side imports only its own code.
    (cd "$repo" && env -i PATH="$PATH" HOME="$home" SESSION_INDEX_PROJECTS="$empty" SESSION_INDEX_DB="$db" \
      PYTHONPATH="$code" PYTHONDONTWRITEBYTECODE=1 "$py" -P -m session_index.cli --db-path "$db" --projects-dir "$empty" "$@" >"$out/$n.out" 2>&1
      echo "exit $?" >>"$out/$n.out")
    printf '%s\n' "$line" >"$out/$n.cmd"
  done <"$cmds"
  rm -rf "$empty"
}

for side in old new; do
  code=$w/old
  [ $side = new ] && code=$repo
  # The venv's editable install points at the repo, so make sure the old side really imports its own package.
  got=$(env -i PYTHONPATH="$code" PYTHONDONTWRITEBYTECODE=1 "$py" -P -c 'import session_index; print(session_index.__file__)')
  case $got in "$code"/*) ;; *) echo "error: the $side side imports $got, not $code" >&2; exit 1 ;; esac
  run "$code" "$w/$side.db" "$w/out/$side/plain" "$w/cmds.plain" "$w/home"
  run "$code" "$w/$side.db" "$w/out/$side/priced" "$w/cmds.priced" "$w/priced"
done

n=$(ls "$w"/out/new/*/*.out | wc -l | tr -d ' ')
errs=$(grep -l "^exit [^0]" "$w"/out/new/*/*.out | sed "s|$w/out/new/||" | tr '\n' ' ')
diff -r "$w/out/old" "$w/out/new" >"$w/diff.txt" 2>&1
if [ ! -s "$w/diff.txt" ]; then
  echo "IDENTICAL: $n outputs (nonzero exits: ${errs:-none})"
else
  echo "DIFFERENT:"
  head -60 "$w/diff.txt"
  exit 1
fi
