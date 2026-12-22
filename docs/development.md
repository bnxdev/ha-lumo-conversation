# Development

In a virtual environment, with [uv](https://docs.astral.sh/uv/) installed (`pip install uv`):

```sh
bash .github/actions/setup-ha/install.sh
pytest
```

The script installs the newest Home Assistant with what the tests need, at the versions that release was shipped with. The pull request checks use the same script, through the action next to it.

## Linting

```sh
REQUIREMENTS=requirements_lint.txt bash .github/actions/setup-ha/install.sh
ruff check .
ruff format .
mypy
```

The settings are in [`pyproject.toml`](../pyproject.toml), and the same checks run on each pull request.

## Testing

Supply a Lumo API key in the `LUMO_API_KEY` environment variable to run the optional live tests.

To see which lines no test ran:

```sh
pytest --cov
```

Each pull request fails when less than 90% of the integration is covered.

## Reference

Each pull request is tested against these Home Assistant releases:

| Home Assistant | Python | Why |
| --- | --- | --- |
| 2025.8.3 | 3.13 | The oldest supported release, to catch use of anything newer releases added. |
| 2026.2.3 | 3.13 | The last release that runs on Python 3.13. Home Assistant 2026.3 and newer need Python 3.14. |
| Latest | 3.14 | The newest release the test package supports, to catch changes in Home Assistant itself. |

The rows are defined in [`validate.yml`](../.github/workflows/validate.yml).

The Python version each release needs is the `requires_python` field of the [`homeassistant` releases on PyPI](https://pypi.org/project/homeassistant/#history).
