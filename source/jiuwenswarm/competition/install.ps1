$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = "python"
$OpenJiuwenCommit = "9dbdeacbd12f8f0e833f2c9797ce117471fbe2a7"

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "Git is required. Install Git for Windows or run: conda install -c conda-forge git"
}

& $Python -m pip install --upgrade pip setuptools wheel
& $Python -m pip uninstall openjiuwen -y
& $Python -m pip install --no-cache-dir "openjiuwen @ git+https://gitcode.com/openJiuwen/agent-core.git@$OpenJiuwenCommit"
& $Python -m pip install -e "$Root[test]"
& $Python -m pip install -r "$PSScriptRoot\skills\quant-investment-workflow\requirements.txt"
& $Python -c "import openjiuwen.auto_harness.infra; print('openJiuwen compatibility OK')"
& $Python "$PSScriptRoot\install_skill.py" --source "$PSScriptRoot\skills\quant-investment-workflow"
& $Python -c "from jiuwenswarm.common.utils import get_agent_skills_dir; p=get_agent_skills_dir()/'quant-investment-workflow'/'SKILL.md'; assert p.is_file(), p; print(f'Skill discovery path OK: {p}')"
& $Python -m pip check
Write-Host "JiuwenSwarm and quant investment Skill are ready. Restart jiuwenswarm-start before Web use."
