# JSON Schema Tests

This directory contains automated tests to validate the JSON schemas in this repository.

## Prerequisites

- Python 3.10 or higher
- `pytest` and `jsonschema`

Install the test dependencies from the repository root:

```powershell
pip install -r tests/requirements.txt
```

## Running Tests

### Run all test suites

```powershell
pytest tests/
```

### Run a specific domain suite

```powershell
pytest tests/validate-fabric-schemas_test.py
pytest tests/validate-teams-schemas_test.py
```

### Run with verbose output

```powershell
pytest tests/ -v
```

### Run with detailed failure information

```powershell
pytest tests/ -vv
```

## Contributing New Tests

When adding new schema validation tests:

1. Follow the existing pattern using `@pytest.mark.parametrize` to run tests against all JSON files
2. Discover schema files deterministically and keep tests runnable offline
3. Include both positive and negative payload test cases for widely used schemas
4. Provide clear error messages that include the file path and specific issue
5. Update this README and `.github/workflows/` when adding a new domain suite

### Current Test Scope

- `tests/validate-fabric-schemas_test.py`: Validates JSON schemas and `definitionStructure` instance documents in the `fabric/` directory.
- `tests/validate-teams-schemas_test.py`: Validates all schemas under `teams/` plus positive and negative payload fixtures against `teams/v1.31/MicrosoftTeams.schema.json`.

## CI/CD Integration

These tests run via GitHub Actions workflows (`.github/workflows/validate-fabric-schemas.yml` and `.github/workflows/validate-teams-schemas.yml`) on pull requests before changes are merged.
