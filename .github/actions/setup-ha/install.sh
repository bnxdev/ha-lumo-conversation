#!/usr/bin/env bash
# Installs a Home Assistant release with the requirements of the tests.
#
# Used by the action next to it, and by hand in a virtual environment, see
# docs/development.md. Needs uv. Takes its settings from the environment:
#   TEST_PACKAGE  version of pytest-homeassistant-custom-component, such as
#                 "==0.13.272". Empty for the newest.
#   REQUIREMENTS  the requirements file to install. requirements_test.txt
#                 when not set.
#   EXTRA         one more requirement. Empty for none.
set -euo pipefail

REQUIREMENTS="${REQUIREMENTS:-requirements_test.txt}"

# Two small files in the temporary folder, which the runner clears itself.
pin="$(mktemp)"
conversation="$(mktemp)"

# Holds the test package at the version asked for, in both installs below.
echo "pytest-homeassistant-custom-component${TEST_PACKAGE:-}" > "$pin"

# Two installs. The first brings in Home Assistant, which holds the list of
# versions it was shipped with. The second moves everything else to those
# versions: without it, newer releases of its dependencies are installed, and
# the test package may not work with them.
uv pip install -c "$pin" -r "$REQUIREMENTS"

ha="$(python -c 'import importlib.util, pathlib; print(pathlib.Path(importlib.util.find_spec("homeassistant").origin).parent)')"
# What the conversation component of this release requires. The tests load
# it, and the list differs from one release to the next.
python -c 'import json, sys; print(*json.load(open(sys.argv[1]))["requirements"], sep="\n")' \
  "$ha/components/conversation/manifest.json" > "$conversation"

uv pip install \
  -c "$ha/package_constraints.txt" \
  -c "$pin" \
  -r "$REQUIREMENTS" \
  -r "$conversation" \
  ${EXTRA:+"$EXTRA"}

python -c 'import homeassistant.const as c; print("Installed Home Assistant", c.__version__)'
