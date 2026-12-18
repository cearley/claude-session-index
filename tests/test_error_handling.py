"""Step 2, Commit D: narrow SessionIndexer._parse_session's `try` to the file
I/O itself. A bug surfacing deep inside parsing.scan_transcript (as opposed
to the file being unreadable) is no longer silently swallowed and turned
into "this whole file failed to parse" -- it propagates, so a real
regression in parsing logic shows up as a loud test/CI failure instead of a
quiet stderr print and a dropped file."""

import json

import pytest


def test_file_io_error_is_caught_and_returns_none(indexer, tmp_path):
    missing = tmp_path / "does-not-exist.jsonl"
    assert indexer._parse_session(missing) is None


def test_bug_inside_scan_transcript_propagates_instead_of_being_swallowed(indexer, tmp_path):
    # customTitle is normally a string; a non-string value reaches
    # title_display.startswith(">>>") and raises -- a genuine bug in the
    # transcript's shape, not an I/O problem, so _parse_session must not
    # catch it.
    path = tmp_path / "malformed-entry.jsonl"
    path.write_text(json.dumps({"type": "custom-title", "customTitle": 12345}) + "\n")
    with pytest.raises(AttributeError):
        indexer._parse_session(path)
