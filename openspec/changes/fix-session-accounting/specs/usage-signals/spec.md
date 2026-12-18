## ADDED Requirements

### Requirement: Cost and friction group projects by identity
`sessions cost --by project` and `sessions friction --by project` SHALL put sessions in one bucket per project identity (`project_id`, else the legacy `project_name` for a row without one) and label it with the project's name (`projects.name`, else the id's last path segment, else `project_name`). Estimated cost SHALL be priced per identity bucket. Field meanings are defined in `docs/DOMAIN.md` (Project).

#### Scenario: Two folders, one project
- **WHEN** two sessions come from differently named project folders whose working directories resolve to the same `project_id`
- **THEN** `cost(by="project")` and `friction(by="project")` SHALL each return one row for both, labelled with the project's name
- Source: `tests/test_session_accounting.py::test_cost_by_project_groups_by_project_identity`, `tests/test_session_accounting.py::test_friction_by_project_groups_by_project_identity`, `tests/test_session_accounting.py::test_cli_cost_by_project_shows_the_project_name`

#### Scenario: Cost priced per identity bucket
- **WHEN** a price table is set and the same two sessions are grouped by project
- **THEN** the one row's estimated cost SHALL cover both sessions' tokens
- Source: `tests/test_session_accounting.py::test_cost_by_project_prices_the_identity_bucket`

#### Scenario: Missing project record
- **WHEN** a session's `projects` row is missing
- **THEN** its bucket SHALL be labelled with the last path segment of its id, for example `api` for `/x/clienta/api`
- Source: `tests/test_session_accounting.py::test_project_label_is_the_ids_last_segment_when_projects_row_is_missing`

#### Scenario: Row without a project identity
- **WHEN** a session has no `project_id`
- **THEN** it SHALL be grouped and labelled by its `project_name`
- Source: `tests/test_session_accounting.py::test_project_label_falls_back_to_project_name_without_identity`
