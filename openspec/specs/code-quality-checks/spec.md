# code-quality-checks Specification

## Purpose

Defines what the repository's lint check (`just lint`, also run by the local Stop-hook gate) checks, what counts as a new finding, and how the recorded baseline of existing findings may change, so that a check fails on what a change introduces and not on what was already there.

## Requirements

### Requirement: Only new findings fail the lint check
The lint check SHALL fail when a checker reports a finding that the baseline doesn't record, and SHALL pass when every finding is recorded in the baseline. A finding SHALL be identified by its file, checker, rule and message, without line or column numbers, and counted per identity.

#### Scenario: Pre-existing finding
- **WHEN** a checker reports a finding whose identity and count are recorded in the baseline
- **THEN** the lint check SHALL pass
- Source: `tests/test_lint_ratchet.py::test_recorded_finding_passes`

#### Scenario: Moved code
- **WHEN** a recorded finding is reported at a different line of the same file
- **THEN** the lint check SHALL pass
- Source: `tests/test_lint_ratchet.py::test_moved_finding_passes`

#### Scenario: Another instance of a recorded finding
- **WHEN** a finding's identity is reported more times than the baseline records
- **THEN** the lint check SHALL fail and print the finding with its current line
- Source: `tests/test_lint_ratchet.py::test_extra_instance_fails`

### Requirement: Complexity may not rise
The lint check SHALL fail when a function scores over the complexity threshold and either the baseline doesn't record it or its score is higher than the recorded one. A lower score SHALL pass.

#### Scenario: Newly complex function
- **WHEN** a function not in the baseline scores over the threshold
- **THEN** the lint check SHALL fail
- Source: `tests/test_lint_ratchet.py::test_new_complex_function_fails`

#### Scenario: Recorded function gets more complex
- **WHEN** a recorded function scores higher than its recorded score
- **THEN** the lint check SHALL fail
- Source: `tests/test_lint_ratchet.py::test_higher_score_fails`

#### Scenario: Recorded function gets simpler
- **WHEN** a recorded function scores lower than its recorded score
- **THEN** the lint check SHALL pass
- Source: `tests/test_lint_ratchet.py::test_lower_score_passes`

### Requirement: The baseline only shrinks unless growth is explicit
Rewriting the baseline SHALL refuse to add a finding identity, raise a count, or raise a score, unless growth is explicitly allowed.

#### Scenario: Rewrite after a fix
- **WHEN** the baseline is rewritten after a recorded finding was fixed
- **THEN** the new baseline SHALL no longer record it
- Source: `tests/test_lint_ratchet.py::test_rewrite_drops_fixed_findings`

#### Scenario: Rewrite that would grow
- **WHEN** the baseline is rewritten while a finding is not recorded, and growth isn't allowed
- **THEN** the rewrite SHALL fail and leave the baseline unchanged
- Source: `tests/test_lint_ratchet.py::test_rewrite_refuses_growth`
