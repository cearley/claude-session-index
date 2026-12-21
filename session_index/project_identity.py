"""A session's project identity from its working directory (F5, fixes B6/G6; moved out of `indexer.py` in A2
group 0): `resolve_project_identity` and the scratch-dir rule the automation check uses.
"""

from pathlib import Path


def resolve_project_identity(cwd_path: str | None, known_id: str | None = None) -> tuple[str | None, str | None]:
    """Derive a stable project identity from a session's working directory (F5,
    fixes B6/G6). Returns (project_id, display_name) -- project_id is the
    project root's full path, lowercased, so e.g. '/w/Time-Tracking' and
    '/w/time-tracking' collapse to one project while '/a/api' and '/b/api' stay
    two; display_name is the root's last segment with spaces instead of
    hyphens/underscores.

    When cwd exists the root is its enclosing git root, else cwd itself. When
    cwd is gone (repo moved or deleted, DB from another machine) the walk
    can't run, so `known_id` -- the id stored on the session before -- picks
    the root among cwd's ancestors: the one whose path it is, or, for a
    pre-full-path short id, the one whose display name it is. No match leaves
    the root at cwd.
    """
    if not cwd_path:
        return None, None
    path = Path(cwd_path)
    root = _git_root(path) if path.exists() else _hinted_root(path, known_id)
    return str(root).lower(), _display_name(root)


def _display_name(root: Path) -> str:
    """A project root's display name; also, lowercased, the short project_id
    used before full paths."""
    return root.name.replace("-", " ").replace("_", " ").strip() or root.name or str(root)


def _git_root(path: Path) -> Path:
    """The nearest ancestor of `path` (itself included) holding `.git`, else `path`."""
    for current in (path, *path.parents):
        if (current / ".git").exists():
            return current
    return path


def _hinted_root(path: Path, known_id: str | None) -> Path:
    """The ancestor of `path` (itself included) that `known_id` names: by full
    path when it is one, else by display name. `path` when none does. Checked
    outermost first: an old short id came from the git root, which sits above
    any nested folder of the same name (/w/app/packages/app -> /w/app)."""
    if not known_id:
        return path
    for current in (*reversed(path.parents), path):
        key = str(current) if known_id.startswith("/") else _display_name(current)
        if key.lower() == known_id:
            return current
    return path


# Scratch/plugin-test roots, not an insecure-tempfile use (nothing is created
# or opened -- a session's recorded cwd is compared against them).
SCRATCH_DIRS = ("/tmp", "/private/tmp")  # noqa: S108


def is_under_scratch_dir(cwd: str) -> bool:
    """True when cwd is a scratch root or a path under one (`/tmpfoo` is not)."""
    return any(cwd == root or cwd.startswith(root + "/") for root in SCRATCH_DIRS)
