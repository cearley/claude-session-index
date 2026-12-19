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
| `class CostGrouping(str, Enum)` | `enum CostGrouping { Project, Model, Env, Day }` | Use `str, Enum` rather than `StrEnum`, which needs 3.11. Values are the strings the CLI and DB use. |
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

Here is part of it as it is today:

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

Rust-shaped, the target for A0c:

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class ModelUsage:
    model: str
    messages: int
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int
    cache_read_input_tokens: int


class EventKind(str, Enum):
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

`ModelUsage` and `Event` use the keys that `parsing.py` writes today (`_extract_model_usage` and
`_add_event`). A0c makes the change, and its characterization tests keep the CLI output
byte-identical. One loose end: `_add_event` takes an untyped `detail` and stringifies it, so for an API
error the stored text is the Python repr of the error object, truncated. A0c decides whether that stays
text or becomes a small type of its own.

## Why not pydantic or msgspec

Either one would be the package's first runtime dependency, against roadmap §4.0's zero-dependency rule.
Frozen dataclasses already map to Rust structs just as directly, and explicit `to_json`/`from_json` keep
the JSON shape visible in review. (Decision D9, `openspec/changes/archive/2026-12-18-lint-baseline-ratchet/design.md`.)
