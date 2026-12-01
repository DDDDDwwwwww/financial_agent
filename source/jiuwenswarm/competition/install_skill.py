"""Install the competition Skill into JiuwenSwarm's user Skill directory."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path

SKILL_NAME = "quant-investment-workflow"


def data_root() -> Path:
    configured = os.environ.get("JIUWENSWARM_DATA_DIR")
    return Path(configured).expanduser().resolve() if configured else Path.home() / ".jiuwenswarm"


def install(source: Path, root: Path) -> Path:
    source = source.resolve()
    skill_md = source / "SKILL.md"
    if not skill_md.is_file() or f"name: {SKILL_NAME}" not in skill_md.read_text(encoding="utf-8-sig"):
        raise ValueError(f"invalid {SKILL_NAME} source: {source}")
    skills_dir = root / "agent" / "workspace" / "skills"
    skills_dir.mkdir(parents=True, exist_ok=True)
    destination = skills_dir / SKILL_NAME
    with tempfile.TemporaryDirectory(dir=skills_dir) as temporary:
        staged = Path(temporary) / SKILL_NAME
        shutil.copytree(source, staged, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
        backup = skills_dir / f".{SKILL_NAME}.backup"
        if backup.exists():
            shutil.rmtree(backup)
        if destination.exists():
            destination.replace(backup)
        staged.replace(destination)
        if backup.exists():
            shutil.rmtree(backup)
    state_path = skills_dir / "skills_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8-sig")) if state_path.exists() else {}
    local = [
        item for item in state.get("local_skills", [])
        if not isinstance(item, dict) or item.get("name") != SKILL_NAME
    ]
    local.append({"name": SKILL_NAME, "origin": str(source), "source": "local"})
    state["local_skills"] = local
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    if not (destination / "SKILL.md").is_file():
        raise RuntimeError("Skill installation verification failed")
    return destination


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--data-root", type=Path)
    args = parser.parse_args()
    print(f"Skill installed: {install(args.source, (args.data_root or data_root()).resolve())}")


if __name__ == "__main__":
    main()
