"""Records for `sessions skills --retired` (A4 D8)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class UsedSkill:
    """`SkillInventorySQL.used`: a skill or slash command (its `/` kept), with its uses across sessions."""

    name: str
    source: str  # tool or slash, as in session_skills
    total: int
    session_count: int
    last_ts: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SkillPlace:
    """`SkillInventorySQL.used_in`: a session folder a skill or slash command was used in."""

    name: str
    cwd: str
