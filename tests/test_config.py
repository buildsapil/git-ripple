import json

import pytest

from git_ripple.cli import RippleError, config_dir, load_config, main, resolve_config_path


def test_config_dir_follows_xdg(tmp_path):
    assert config_dir() == tmp_path / "xdg" / "git-ripple"


def test_no_argument_uses_the_only_stack(stack):
    assert resolve_config_path(None) == stack.config_dir / "demo.json"


def test_no_argument_with_several_stacks_asks_for_a_name(stack):
    stack.write_config(name="second")
    with pytest.raises(RippleError, match="Several stacks"):
        resolve_config_path(None)


def test_no_argument_and_no_stacks(tmp_path):
    with pytest.raises(RippleError, match="No stack config found"):
        resolve_config_path(None)


def test_a_name_maps_to_the_config_dir(stack):
    assert resolve_config_path("demo") == stack.config_dir / "demo.json"


def test_a_path_is_used_as_is(stack, tmp_path):
    path = stack.write_config(name="elsewhere")
    moved = tmp_path / "my-stack.json"
    path.rename(moved)
    assert resolve_config_path(str(moved)) == moved


def test_trunk_defaults_to_origin_main(stack, tmp_path):
    path = tmp_path / "plain.json"
    path.write_text(json.dumps({"repo": str(stack.work), "branches": ["p1"]}))
    config = load_config(path)
    assert config["trunk"] == "origin/main"
    assert config["name"] == "plain"


@pytest.mark.parametrize(
    "body, message",
    [
        ({"branches": ["p1"]}, "must include repo"),
        ({"repo": "", "branches": ["p1"]}, "must include repo"),
        ({"repo": "/nowhere/at/all", "branches": ["p1"]}, "does not look like a Git checkout"),
        ({"repo": "WORK", "branches": []}, "at least one branch"),
        ({"repo": "WORK", "branches": ["p1", ""]}, "non-empty string"),
    ],
)
def test_bad_configs_are_rejected(stack, tmp_path, body, message):
    if body.get("repo") == "WORK":
        body["repo"] = str(stack.work)
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(body))
    with pytest.raises(RippleError, match=message):
        load_config(path)


def test_invalid_json_is_reported(tmp_path, capsys):
    path = tmp_path / "broken.json"
    path.write_text("{ not json")
    assert main([str(path), "--list"]) == 1
    assert "Invalid JSON" in capsys.readouterr().err
