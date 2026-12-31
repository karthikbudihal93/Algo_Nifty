# Contributing

Thank you for your interest in improving Algo_Nifty.

## Before you start

- Read the project README and this guide.
- Open an issue to discuss substantial changes before starting work.
- Keep changes focused and explain the problem they solve.
- Do not include broker credentials, access tokens, account identifiers, personal data, runtime logs, or local trading records in commits or issue attachments.
- Never add proprietary strategies or private customer information.

## Development setup

Use Python 3.11 or newer and create a virtual environment.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r .\nifty_bot\requirements.txt
pip install -r .\requirements-dev.txt
```

## Quality checks

Run the following before opening a pull request:

```bash
python -m compileall -q nifty_bot automation
pytest -q
```

For changes to trading calculations or execution behaviour, include tests that demonstrate expected behaviour and explain any assumptions. Do not use live broker credentials or place live orders as part of testing.

## Pull requests

A good pull request includes:

1. A clear problem statement.
2. A concise description of the implementation.
3. Tests and their results.
4. Any compatibility or configuration changes.
5. Screenshots for dashboard changes, with account details and sensitive data removed.

Do not modify live-trading behaviour, strategy parameters, or risk controls without an issue discussing the change first.

## Licensing

The repository maintainer will confirm the project licence before accepting external contributions. Until a licence is added, do not assume that the code is available for reuse or redistribution.
