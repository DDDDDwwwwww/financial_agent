#!/usr/bin/env sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PYTHON_BIN=${PYTHON_BIN:-python3}
OPENJIUWEN_COMMIT=9dbdeacbd12f8f0e833f2c9797ce117471fbe2a7

command -v git >/dev/null 2>&1 || { echo "Git is required." >&2; exit 1; }
"$PYTHON_BIN" -m pip install --upgrade pip setuptools wheel
"$PYTHON_BIN" -m pip uninstall -y openjiuwen || true
"$PYTHON_BIN" -m pip install --no-cache-dir \
  "openjiuwen @ git+https://gitcode.com/openJiuwen/agent-core.git@$OPENJIUWEN_COMMIT"
"$PYTHON_BIN" -m pip install -e "$ROOT[test]"
"$PYTHON_BIN" -m pip install -r "$ROOT/competition/skills/quant-investment-workflow/requirements.txt"
"$PYTHON_BIN" -c "import openjiuwen.auto_harness.infra; print('openJiuwen compatibility OK')"
"$PYTHON_BIN" "$ROOT/competition/install_skill.py" --source "$ROOT/competition/skills/quant-investment-workflow"
"$PYTHON_BIN" -c "from jiuwenswarm.common.utils import get_agent_skills_dir; p=get_agent_skills_dir()/'quant-investment-workflow'/'SKILL.md'; assert p.is_file(), p; print(f'Skill discovery path OK: {p}')"
"$PYTHON_BIN" -m pip check
