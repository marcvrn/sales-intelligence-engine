# Contributing

Use synthetic calls and fixtures for all examples, tests, and public issues. Keep transcripts, credentials, databases, and generated customer reports under `private/` or outside the repository.

## Set up development

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[pdf]'
python -m unittest discover -s tests
```

The tests use temporary databases and mocked Jev responses. They do not need a key or make live classification requests. Installing the PDF extra includes the PDF export tests. GitHub Actions runs the suite on Python 3.10 and 3.12.

## Submit a change

1. Describe the user-visible problem and the intended behavior.
2. Keep the change focused. Preserve existing workspace data and avoid new service dependencies unless the feature needs them.
3. Add a behavior test for changed import, classification, query, or export behavior.
4. Run the tests and the affected CLI command with synthetic data.
5. Update the relevant guide if commands or behavior change.
6. Inspect `git diff --cached` before committing. Do not force-add ignored private files.

A pull request should explain what changed and how you checked it. Never attach real call excerpts, contact details, API keys, or workspace files. For an API problem, include the sanitized error and reproduction steps rather than credentials or customer data.

The project is MIT licensed. Contributions are provided under the same license.
