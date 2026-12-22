# Development

In a virtual environment, with [uv](https://docs.astral.sh/uv/) installed (`pip install uv`):

```sh
bash .github/actions/setup-ha/install.sh
pytest
```

The script installs the newest Home Assistant with what the tests need, at the versions that release was shipped with. The pull request checks use the same script, through the action next to it.

Home Assistant and its test helpers come from [`pytest-homeassistant`](https://pypi.org/project/pytest-homeassistant/), which Home Assistant publishes with each release. It needs the Python version of that release, currently 3.14.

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
| Latest | 3.14 | The newest release, to catch changes in Home Assistant itself. |

The rows are defined in [`validate.yml`](../.github/workflows/validate.yml).

`pytest-homeassistant` exists since Home Assistant 2026.11.

Older HA version use the predecessor `pytest-homeassistant-custom-component` which is no longer updated.

The tests import the helpers from [`tests/common.py`](../tests/common.py), which takes them from whichever of the two is installed.

To run the tests against one of the older releases, name its test package as the row in `validate.yml` does:

```sh
TEST_PACKAGE="pytest-homeassistant-custom-component==0.13.316" bash .github/actions/setup-ha/install.sh
```

The two test packages do not work side by side, so the script removes the one it was not asked for. An environment set up with one can be moved to the other by running the script again.

The Python version each release needs is the `requires_python` field of the [`homeassistant` releases on PyPI](https://pypi.org/project/homeassistant/#history).
