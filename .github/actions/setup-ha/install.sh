#!/usr/bin/env bash
# Installs a Home Assistant release with the requirements of the tests.
#
# Used by the action next to it, and by hand in a virtual environment, see
# docs/development.md. Needs uv. Takes its settings from the environment:
#   TEST_PACKAGE  the package that brings in Home Assistant and its test
#                 helpers. Each of its releases is built for one Home Assistant
#                 release. The newest pytest-homeassistant when not set. Home
#                 Assistant releases before 2026.11 need its predecessor, such
#                 as "pytest-homeassistant-custom-component==0.13.272".
#   REQUIREMENTS  the requirements file to install. requirements_test.txt
#                 when not set.
#   EXTRA         one more requirement. Empty for none.
set -euo pipefail

TEST_PACKAGE="${TEST_PACKAGE:-pytest-homeassistant}"
REQUIREMENTS="${REQUIREMENTS:-requirements_test.txt}"

# The two test packages do not work side by side: both load themselves into
# pytest, and the one left behind fails against the Home Assistant release of
# the other. An environment that was set up with the other one loses it here.
case "$TEST_PACKAGE" in
  pytest-homeassistant-custom-component*) other="pytest-homeassistant" ;;
  *) other="pytest-homeassistant-custom-component" ;;
esac
if uv pip show --quiet "$other" 2> /dev/null; then
  uv pip uninstall "$other"
fi

# A small file in the temporary folder, which the runner clears itself.
conversation="$(mktemp)"

# Two installs. The first brings in Home Assistant, which holds the list of
# versions it was shipped with. The second moves everything else to those
# versions: without it, newer releases of its dependencies are installed, and
# the test package may not work with them.
uv pip install "$TEST_PACKAGE" -r "$REQUIREMENTS"

ha="$(python -c 'import importlib.util, pathlib; print(pathlib.Path(importlib.util.find_spec("homeassistant").origin).parent)')"
# What the conversation component of this release requires. The tests load
# it, and the list differs from one release to the next.
python -c 'import json, sys; print(*json.load(open(sys.argv[1]))["requirements"], sep="\n")' \
  "$ha/components/conversation/manifest.json" > "$conversation"

uv pip install \
  -c "$ha/package_constraints.txt" \
  "$TEST_PACKAGE" \
  -r "$REQUIREMENTS" \
  -r "$conversation" \
  ${EXTRA:+"$EXTRA"}

python -c 'import homeassistant.const as c; print("Installed Home Assistant", c.__version__)'
