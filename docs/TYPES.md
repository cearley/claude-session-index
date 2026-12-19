# Type conventions

How to write types in `session_index/` so that they are strict-clean and map directly to Rust, in case
of a later port. Standard library only: the package has no runtime dependencies (roadmap §4.0), so no
pydantic, msgspec or attrs.

The linters enforce *typed*: pyright runs in `strict` mode, and ruff selects `ANN`, including `ANN401`
(no explicit `Any`). Both are ratcheted (`just lint`), so new code must be fully typed, while old code
improves item by item. This page covers *Rust-shaped*, which only review can check.

## The mapping

| Python (3.10 floor) | Rust | Notes |
|---|---|---|
| `@dataclass(frozen=True, slots=True, kw_only=True)` | `struct` | Frozen, because Rust values are immutable by default. `kw_only` keeps construction explicit, like a struct literal. |
| `class CostGrouping(TextEnum)` | `enum CostGrouping { Project, Model, Env, Day }` | `records.TextEnum` is a `str, Enum` whose members print and format as their value on every version (a plain one prints `Class.MEMBER`, and `StrEnum` needs 3.11). Values are the strings the CLI and DB use; write `.value` at the DB boundary. |
| Union of dataclasses, each with a `kind: Literal["..."]` field | `enum` with data | Narrow it with `match`; strict pyright reports a missing case (`reportMatchNotExhaustive`). An `if x.kind == ...` chain gets no such check. |
| `X \| None` | `Option<X>` | Never use a sentinel value (`""`, `0`, `-1`) to mean "missing". |
| `list[X]`, `tuple[X, ...]` | `Vec<X>` | Use `tuple` for a fixed record only when it's private. Otherwise use a dataclass. |
| `dict[K, V]` with one value type | `HashMap<K, V>` | A dict is fine for a real map. For a record, use a dataclass. |
| `to_json()` / `from_json()` methods | `serde` `Serialize` / `Deserialize` | Write them out at the JSON boundary (`--json` output, config, hook payloads), with fixed key names and order. |

## Rules

- **No `Any`**, whether written out or leaking in. A `dict(sqlite3.Row)` or a `json.loads` result is
  `Any`, so turn it into a dataclass at the boundary where it comes in, not where it's used.
- **No mixed-value dicts in APIs.** `dict[str, int | str | None]` keyed by column name is a
  `HashMap<String, Value>` in Rust. If the keys are known, the type is a struct.
- **Closed string sets are enums.** `--by` choices, roles and event kinds are each a fixed set; the
  type should say so.
- **Optional fields say why.** `estimated_cost: float | None` is `None` when there's no price table. Put
  that in the field's comment, or split it into its own type.
- **Parse once.** Raw JSONL, SQL rows and hook payloads become typed values at the parsing boundary
  (`parsing.py`, the SQL layer, `topic_capture.py`), and everything past that point uses the types.

## Worked example: `parsing.TranscriptFacts`

Here is part of it as it was before A0c:

```python
@dataclass
class TranscriptFacts:
    user_prompts: list[str]
    tools: dict[str, int]
    models: list[dict]
    model: str | None
    events: list[dict]
    active_minutes: int
    has_compaction: bool
```

Most of it already maps: `list[str]` is `Vec<String>`, `dict[str, int]` (tool name to count) is a real
map, and `str | None` is `Option<String>`. Two kinds of field don't map:

- **`list[dict]`**: each dict has fixed keys, so it should be a dataclass.
- **The dataclass itself**: it's mutable, and its fields are positional.

Rust-shaped, as A0c made it (`session_index/records/transcript.py`, in part):

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class ModelUsage:
    model: str
    messages: int
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int
    cache_read_input_tokens: int


class EventKind(TextEnum):
    TOOL = "tool"
    AGENT = "agent"
    SKILL = "skill"
    USER = "user"
    SLASH = "slash"
    INTERRUPT = "interrupt"
    ERROR = "error"
    COMPACT = "compact"


@dataclass(frozen=True, slots=True, kw_only=True)
class Event:
    seq: int
    ts: str | None
    kind: EventKind
    name: str | None  # tool/agent/skill/slash name, compaction trigger, or the failing tool; None if none
    detail: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class TranscriptFacts:
    user_prompts: tuple[str, ...]
    tools: dict[str, int]
    models: tuple[ModelUsage, ...]
    model: str | None
    events: tuple[Event, ...]
    active_minutes: int
    has_compaction: bool
```

And in Rust (serde derives shown on the enum only):

```rust
use std::collections::HashMap;

pub struct ModelUsage {
    pub model: String,
    pub messages: u64,
    pub input_tokens: u64,
    pub output_tokens: u64,
    pub cache_creation_input_tokens: u64,
    pub cache_read_input_tokens: u64,
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "lowercase")] // "tool", "agent", ... as stored today
pub enum EventKind {
    Tool,
    Agent,
    Skill,
    User,
    Slash,
    Interrupt,
    Error,
    Compact,
}

pub struct Event {
    pub seq: u32,
    pub ts: Option<String>,
    pub kind: EventKind,
    pub name: Option<String>,
    pub detail: Option<String>,
}

pub struct TranscriptFacts {
    pub user_prompts: Vec<String>,
    pub tools: HashMap<String, u64>,
    pub models: Vec<ModelUsage>,
    pub model: Option<String>,
    pub events: Vec<Event>,
    pub active_minutes: u32,
    pub has_compaction: bool,
}
```

`ModelUsage` and `Event` use the keys that `parsing.py` wrote before (`_extract_model_usage` and
`_add_event`), and the indexer writes the same rows, with `kind.value` as the stored text. `Event.detail`
stays text (A0c's D8): `_add_event` stringifies it, so for an API error the stored text is the Python
repr of the error object, truncated. Query results follow the same pattern: each query has a row record in
`session_index/records/`, built by `rows_as`/`row_as`, which fail when the columns aren't exactly the
record's fields, and `tests/test_records.py` checks the columns of every query mapped through them against its record.

## Input boundaries: CLI arguments and config

The two other places untyped values come in follow the same rule: check once, then use the record.

- **CLI arguments.** Each subcommand has a frozen record in `records/args.py` holding its options plus the global
  ones. A handler's first line maps argparse's namespace to it, and the handler reads only the record after that:

  ```python
  def _cmd_cost(args: argparse.Namespace) -> None:
      a = records.args_as(records.CostArgs, args)
      group = records.CostGrouping(a.by)  # a choices= option stays str; the handler makes the enum
  ```

  `args_as` raises when the namespace keys (less `command`, `func` and the nested subcommand dests) aren't exactly
  the record's fields, and converts nothing, like `row_as`. Field types are what the namespace holds once `main()`
  has prepared it: a `type=` function's return type, `str` for a `choices=` option, `X | None` where the default
  is `None`, and the `db_path: Path`, `projects_dirs: tuple[Path, ...]` and `project_id` that `_prepare_args` sets.
  `tests/test_cli_arg_records.py` parses every subcommand through the real parser and checks each record's fields
  against the parser's options and each value against its declared type.
- **Config.** `config.json` becomes a frozen `records.Config` in `Config.from_json`, checked by a table of
  config key → (field, checker) down to every list and map element:

  ```python
  _CHECKS = {
      "clients": _Check("clients", _is_str_list, _STR_LIST, _as_tuple),
      "projects_dirs": _Check("file_projects_dirs", _is_str_or_str_list, "a string or a list of strings", _as_tuple),
      ...
  }
  cfg, problems = Config.from_json(json.loads(text), DEFAULTS)
  ```

  A value that fails is dropped as a whole (the default applies) and reported as one line, e.g.
  `ignoring "clients": expected a list of strings`; `bool` doesn't pass as an `int`. The getters in `config.py`
  read the record.

## Why not pydantic or msgspec

Either one would be the package's first runtime dependency, against roadmap §4.0's zero-dependency rule.
Frozen dataclasses already map to Rust structs just as directly, and explicit `to_json`/`from_json` keep
the JSON shape visible in review. (Decision D9, `openspec/changes/archive/2026-12-18-lint-baseline-ratchet/design.md`.)
