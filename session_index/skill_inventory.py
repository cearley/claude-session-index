"""`sessions skills --retired` (A4 D8): the skills and slash commands sessions used that have no definition on disk now.
A name is defined by a skill folder or command file in a config directory, an installed plugin, or a project it was
used in, or by Claude Code's own list (`builtin_commands.txt`). Where those are, and how a skill gets its name, is
https://code.claude.com/docs/en/skills. Reads files and the DB; writes neither."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Iterator, Sequence
from itertools import islice, takewhile
from pathlib import Path
from typing import cast

try:
    from . import records
    from .records import SkillPlace, UsedSkill
    from .search_filters import OWNER_FILLS, Filters
    from .sql import SkillInventorySQL, Template
except ImportError:  # script mode: session_index/ itself on sys.path
    import records
    from records import SkillPlace, UsedSkill
    from search_filters import OWNER_FILLS, Filters
    from sql import SkillInventorySQL, Template

BUILTIN_FILE = Path(__file__).with_name("builtin_commands.txt")
SKILL_FILE = "SKILL.md"
NOTHING = "Every skill and slash command used has a definition on disk."
NOTE = (
    "These can be listed though they still exist: skills from folders added with --add-dir, project skills whose"
    " folder is gone, and commands a plugin's code adds."
)
_FRONTMATTER_LINES = 60  # `name` comes early; a file with no closing `---` isn't read further
_NAME_RE = re.compile(r"""name:\s*(["']?)(.+?)\1\s*(?:\s#.*)?$""")
_WHO = ("own", "agents")
_USED = Template(
    SkillInventorySQL.used, choices={who: {t: OWNER_FILLS[t][who] for t in ("skills", "events")} for who in _WHO}
)
_USED_IN = Template(SkillInventorySQL.used_in, choices={who: {"skills": OWNER_FILLS["skills"][who]} for who in _WHO})


def retired(conn: sqlite3.Connection, projects_dirs: Sequence[Path], *, agents: bool) -> list[UsedSkill]:
    """The used names with no definition, last used first."""
    who = "agents" if agents else "own"
    used = records.rows_as(UsedSkill, conn.execute(_USED.render(Filters(), who)))
    places: dict[str, set[Path]] = {}
    for place in records.rows_as(SkillPlace, conn.execute(_USED_IN.render(Filters(), who))):
        places.setdefault(place.name, set()).add(Path(place.cwd))
    known = builtins().union(*(config_names(d.parent) for d in projects_dirs))
    projects = _Projects()
    return [u for u in used if bare(u.name) not in known and not projects.define(bare(u.name), places.get(u.name, ()))]


def bare(name: str) -> str:
    return name.removeprefix("/")


def builtins() -> set[str]:
    lines = BUILTIN_FILE.read_text(encoding="utf-8").splitlines()
    return {line for line in lines if line and not line.startswith("#")}


def config_names(config_dir: Path) -> set[str]:
    """What a Claude Code config directory defines: its own skills and commands, and its plugins'."""
    names = folder_names(config_dir) | set(_skill_names(config_dir / "skills" / "synced"))
    for plugin, root in _plugins(config_dir):
        names |= plugin_names(plugin, root)
    return names


def folder_names(root: Path) -> set[str]:
    """The skills and commands of a config directory, or of a project's `.claude`."""
    return {*_skill_names(root / "skills"), *_command_names(root / "commands")}


def plugin_names(plugin: str, root: Path) -> set[str]:
    """A plugin's skills, by their full and bare names, and its commands."""
    skills = {*_skill_names(root / "skills"), *_skill_names(root)}
    if (root / SKILL_FILE).is_file():
        skills.add(frontmatter_name(root / SKILL_FILE) or plugin)
    own = f"{plugin}:"
    full = {name if name.startswith(own) else own + name for name in (*skills, *_command_names(root / "commands"))}
    return full | {name.removeprefix(own) for name in skills}


def _entries(folder: Path, pattern: str) -> Iterator[Path]:
    """`folder.glob(pattern)`, with a missing or unreadable folder reading as empty."""
    try:
        yield from folder.glob(pattern)
    except OSError:
        return


def _skill_names(folder: Path) -> Iterator[str]:
    """Each skill folder's name, and its frontmatter `name` when it has one: either invokes it."""
    for path in _entries(folder, f"*/{SKILL_FILE}"):
        yield path.parent.name
        name = frontmatter_name(path)
        if name:
            yield name


def _command_names(folder: Path) -> Iterator[str]:
    for path in _entries(folder, "**/*.md"):
        yield ":".join(path.relative_to(folder).with_suffix("").parts)


def frontmatter_name(path: Path) -> str | None:
    """The `name` in a SKILL.md's frontmatter, or None. One line is matched; the file isn't parsed as YAML."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = [line.rstrip() for line in islice(f, _FRONTMATTER_LINES)]
    except OSError:
        return None
    if not lines or lines[0] != "---":
        return None
    head = takewhile(lambda line: line != "---", lines[1:])
    return next((found.group(2) for found in map(_NAME_RE.match, head) if found), None)


def _plugins(config_dir: Path) -> Iterator[tuple[str, Path]]:
    """Each plugin install in `installed_plugins.json`: the plugin's name and its folder."""
    try:
        data: object = json.loads((config_dir / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for key, installs in _obj(_obj(data).get("plugins")).items():
        for install in cast("list[object]", installs) if isinstance(installs, list) else []:
            path = _obj(install).get("installPath")
            if isinstance(path, str) and path:
                yield key.partition("@")[0], Path(path)


def _obj(value: object) -> dict[str, object]:
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def project_folders(cwd: Path) -> list[Path]:
    """`cwd` and its parents up to the repository root; only `cwd` outside a repository."""
    folders = [cwd, *cwd.parents]
    root = next((i for i, folder in enumerate(folders) if (folder / ".git").exists()), 0)
    return folders[: root + 1]


class _Projects:
    """Whether a project a name was used in defines it, reading each folder once."""

    def __init__(self) -> None:
        self._names: dict[Path, set[str]] = {}

    def define(self, name: str, cwds: Iterable[Path]) -> bool:
        return any(self._defines(folder, name) for cwd in cwds for folder in project_folders(cwd))

    def _defines(self, folder: Path, name: str) -> bool:
        if folder not in self._names:
            self._names[folder] = folder_names(folder / ".claude")
        return name in self._names[folder] or _nested(folder, name)


def _nested(folder: Path, name: str) -> bool:
    """Whether `<path>:<skill>` names a skill in `<path>/.claude/skills` under `folder`."""
    path, colon, skill = name.rpartition(":")
    parts = Path(path).parts
    if not colon or not skill or not parts or Path(path).is_absolute() or ".." in parts:
        return False
    return (folder / path / ".claude" / "skills" / skill / SKILL_FILE).is_file()


def report(rows: Sequence[UsedSkill]) -> list[str]:
    """`--retired`'s output."""
    if not rows:
        return [NOTHING]
    lines = [
        f"  {(r.last_ts or 'unknown')[:10]:<10}  {r.name:<40} ({r.source:<5})  {r.total:>5,} uses"
        f"  ({r.session_count} sessions)"
        for r in rows
    ]
    return ["Used before, with no definition on disk now; last used first:", "", *lines, "", NOTE]
