import json

from competition.install_skill import SKILL_NAME, install


def test_install_skill_is_discoverable_and_idempotent(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "SKILL.md").write_text(
        f"---\nname: {SKILL_NAME}\ndescription: test\n---\n", encoding="utf-8"
    )
    (source / "script.py").write_text("print('ok')\n", encoding="utf-8")
    root = tmp_path / "data"
    destination = install(source, root)
    install(source, root)
    assert (destination / "SKILL.md").is_file()
    assert (destination / "script.py").is_file()
    state = json.loads(
        (root / "agent" / "workspace" / "skills" / "skills_state.json").read_text(
            encoding="utf-8"
        )
    )
    assert [item["name"] for item in state["local_skills"]].count(SKILL_NAME) == 1
