"""format_shape.observe (A5 D1, D2): the format values one transcript holds, keyed by version.

Expected values are written out from the design's table, never computed by the code under test."""

import ast
import sys
from pathlib import Path

from session_index import format_shape
from session_index.records import FormatKind, FormatSighting

T1 = "2026-12-01T10:00:00.000Z"
T2 = "2026-12-01T10:05:00.000Z"


def values(sightings: tuple[FormatSighting, ...]) -> set[tuple[str, str]]:
    return {(s.kind.value, s.value) for s in sightings}


def test_values_of_each_kind() -> None:
    entries = [
        {"type": "system", "subtype": "turn_duration", "version": "2.1.350", "timestamp": T1},
        {"type": "attachment", "attachment": {"type": "hook_success", "hookName": "x"}, "version": "2.1.350"},
        {
            "type": "assistant",
            "version": "2.1.350",
            "timestamp": T2,
            "message": {
                "model": "m",
                "content": [
                    {"type": "tool_use", "name": "Read", "input": {"file_path": "/a", "nested_key": 1}},
                    {"type": "text", "text": "hi"},
                ],
                "usage": {"input_tokens": 1, "output_tokens": 2},
            },
        },
    ]
    got = values(format_shape.observe(entries, "2.1.350", T1))
    assert got == {
        ("type", "system"),
        ("type", "attachment"),
        ("type", "assistant"),
        ("subtype", "system/turn_duration"),
        ("subtype", "attachment/hook_success"),
        ("block", "assistant:tool_use"),
        ("block", "assistant:text"),
        ("field", "system.type"),
        ("field", "system.subtype"),
        ("field", "system.version"),
        ("field", "system.timestamp"),
        ("field", "attachment.type"),
        ("field", "attachment.attachment"),
        ("field", "attachment.version"),
        ("field", "assistant.type"),
        ("field", "assistant.version"),
        ("field", "assistant.timestamp"),
        ("field", "assistant.message"),
        ("field", "assistant.message.model"),
        ("field", "assistant.message.content"),
        ("field", "assistant.message.usage"),
        ("field", "assistant.message.usage.input_tokens"),
        ("field", "assistant.message.usage.output_tokens"),
    }


def test_entry_without_version_takes_session_version() -> None:
    entries = [{"type": "ai-title", "aiTitle": "x"}, {"type": "user", "version": "2.1.351", "timestamp": T1}]
    by_value = {s.value: s for s in format_shape.observe(entries, "2.1.350", T1)}
    assert by_value["ai-title"].cc_version == "2.1.350"
    assert by_value["user"].cc_version == "2.1.351"


def test_empty_or_non_string_version_takes_the_fallback() -> None:
    entries = [{"type": "user", "version": ""}, {"type": "summary", "version": 3}]
    got = format_shape.observe(entries, "2.1.350", None)
    assert {s.cc_version for s in got} == {"2.1.350"}
    no_version = format_shape.observe([{"type": "user", "version": ""}], "", None)
    assert {s.cc_version for s in no_version} == {None}


def test_times_are_first_and_last_seen_with_fallback() -> None:
    entries = [{"type": "user", "timestamp": T2}, {"type": "user", "timestamp": T1}, {"type": "user"}]
    user = next(s for s in format_shape.observe(entries, None, "2026-11-30T00:00:00.000Z") if s.value == "user")
    assert (user.first_seen, user.last_seen) == ("2026-11-30T00:00:00.000Z", T2)
    timeless = format_shape.observe([{"type": "user"}], None, None)
    assert {(s.first_seen, s.last_seen) for s in timeless} == {(None, None)}


def test_malformed_entries_are_values_not_errors() -> None:
    entries = [
        {"type": 7, "x": 1},
        {"type": "user", "message": "not an object"},
        {"type": "assistant", "message": {"content": ["not a block", {"no_type": 1}]}},
        ["not", "an", "entry"],
    ]
    got = values(format_shape.observe(entries, None, None))
    assert ("type", "(missing)") in got
    assert ("field", "(missing).x") in got
    assert ("field", "user.message") in got
    assert not any(v.startswith("user.message.") for _k, v in got)
    assert ("block", "assistant:(missing)") in got
    assert sum(1 for k, _v in got if k == "block") == 1


def test_value_length_and_count_caps() -> None:
    long_key = "k" * 300
    many = [{"type": "user", **{f"f{i}": 1 for i in range(2500)}}]
    capped = format_shape.observe([{"type": "user", long_key: 1}], None, None)
    assert max(len(s.value) for s in capped) == 120
    assert len(format_shape.observe(many, None, None)) == 2000


def test_same_entries_same_sightings() -> None:
    entries = [{"type": "user", "version": "1", "timestamp": T1}, {"type": "assistant", "version": "2"}]
    first = format_shape.observe(entries, None, None)
    assert format_shape.observe(entries, None, None) == first
    assert first == tuple(sorted(first, key=lambda s: (s.kind.value, s.value, s.cc_version or "")))
    assert all(isinstance(s.kind, FormatKind) for s in first)


def test_format_shape_imports_only_records_and_stdlib() -> None:
    tree = ast.parse(Path(format_shape.__file__).read_text())
    relative, absolute = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            (relative if node.level else absolute).add(node.module or "")
        elif isinstance(node, ast.Import):
            absolute.update(a.name for a in node.names)
    assert relative == {"records"}
    assert {m.split(".")[0] for m in absolute} - {"records", "__future__"} <= sys.stdlib_module_names


def test_sort_order_is_kind_value_version() -> None:
    entries = [{"type": "user", "version": "2"}, {"type": "user", "version": "1"}, {"type": "user"}]
    got = [(s.kind.value, s.value, s.cc_version) for s in format_shape.observe(entries, None, None)]
    assert got[:3] == [("field", "user.type", None), ("field", "user.type", "1"), ("field", "user.type", "2")]
    assert got[-3:] == [("type", "user", None), ("type", "user", "1"), ("type", "user", "2")]


def test_empty_type_is_missing() -> None:
    got = {(s.kind.value, s.value) for s in format_shape.observe([{"type": ""}], None, None)}
    assert got == {("type", "(missing)"), ("field", "(missing).type")}
