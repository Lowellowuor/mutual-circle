#!/usr/bin/env bash
# End-to-end check against a private, throwaway database and backend.
# The steps are in integration_test.py, shared with integration-test.ps1.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python="$root/backend/.venv/bin/python"
[[ -x "$python" ]] || python="$(command -v python3)"
exec "$python" "$root/scripts/integration_test.py"
