"""CLI help is a skill at every entry point and remains safe offline."""

import inspect
import json
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

from unfold.capability_help import CAPABILITY_HELP
from unfold.help import manifest, skill
from unfold.lib import Unfold
from unfold.operations import CAPABILITIES


def test_all_help_without_runtime(tmp_path):
    # A single fresh process exercises parser dispatch without a provider or store.
    code = r"""
import contextlib, io, sys
from pathlib import Path
from unfold import cli
from unfold.capability_help import CAPABILITY_HELP, COMMAND_HELP
from unfold.help import manifest

def forbidden(*args, **kwargs):
    raise AssertionError("Help attempted to initialize runtime")
cli.Unfold.__init__ = forbidden
for command in [[], *[[n] for n in COMMAND_HELP], *[["call", n] for n in CAPABILITY_HELP]]:
    for flag in ["--help", "-h"]:
        sys.argv = ["unfold", "--library", "/unused", *command, flag]
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            try:
                cli.main()
            except SystemExit as exc:
                assert exc.code == 0, (command, flag, exc.code)
        text = output.getvalue()
        assert text.strip(), command
        if flag == "--help":
            assert '<skill_content name="unfold' in text, command
            assert f"Skill directory: {Path(cli.__file__).resolve().parent}\n" in text, command
            assert "Repository: https://github.com/robotdad/amplifier-smart-tool-unfold\n" in text, command
            assert f"Version: {manifest()['version']}\n" in text, command
            assert "Relative paths in this skill are relative to the skill directory." in text, command
            assert "\n---\n" not in text, command
            assert "\nsmart_tool_format:" not in text, command
            if command:
                for section in ["## When to use", "## Arguments", "## Example", "## Result", "## Constraints and recovery"]:
                    assert section in text, (command, section)
        else:
            assert "usage:" in text and "<skill_content" not in text, command
assert not any(m.startswith("amplifier") for m in sys.modules)
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        env={"PATH": str(tmp_path), "HOME": str(tmp_path)},
    )
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / ".local").exists()


def test_version_flags_without_runtime(tmp_path):
    code = r"""
import contextlib, io, sys
from unfold import cli
from unfold.help import manifest

def forbidden(*args, **kwargs):
    raise AssertionError("Version attempted to initialize runtime")
cli.Unfold.__init__ = forbidden
library = sys.argv[1]
for flag in ["--version", "-V"]:
    sys.argv = ["unfold", "--library", library, flag]
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        try:
            cli.main()
        except SystemExit as exc:
            assert exc.code == 0, (flag, exc.code)
        else:
            raise AssertionError("Version did not exit")
    assert output.getvalue() == manifest()["version"] + "\n", flag
assert not any(m.startswith("amplifier") for m in sys.modules)
"""
    library = tmp_path / "unused-library"
    result = subprocess.run(
        [sys.executable, "-c", code, str(library)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        env={"PATH": str(tmp_path), "HOME": str(tmp_path)},
    )
    assert result.returncode == 0, result.stderr
    assert not library.exists()
    assert not (tmp_path / ".local").exists()


def test_top_level_skill_resources_and_length():
    root = files("unfold")
    source = root.joinpath("SMART_TOOL.md").read_text()
    body = source.split("---", 2)[2].lstrip()
    text = skill()
    assert len(source.splitlines()) < 500
    assert len(body.splitlines()) <= 500
    assert body.rstrip() in text
    assert "\nsmart_tool_format:" not in text
    assert f"Version: {manifest()['version']}\n" in text
    directory = Path(text.split("Skill directory: ", 1)[1].splitlines()[0])
    assert directory.is_absolute()
    for resource in ("SMART_TOOL.md", "lib.py", "resources/advanced_usage.md"):
        assert f"<file>{resource}</file>" in text
        assert root.joinpath(resource).is_file()
        assert (directory / resource).is_file()
    advanced = root.joinpath("resources/advanced_usage.md").read_text()
    assert advanced.startswith("## Assets and packs\n")
    for anchor in (
        "assets-and-packs",
        "caller-direction-and-selected-identity",
        "continue-a-historical-revision-without-resetting-its-project",
        "correct-retained-text-without-creative-revision",
        "footage-audio-and-output",
        "json-capability-adapter",
        "optional-standard-mcp-adapter",
    ):
        assert f"(resources/advanced_usage.md#{anchor})" in body


def test_capability_examples_match_public_arguments():
    assert set(CAPABILITY_HELP) == set(CAPABILITIES)
    for name, (_, example, _, _) in CAPABILITY_HELP.items():
        method = getattr(Unfold, CAPABILITIES[name])
        inspect.signature(method).bind(None, **json.loads(json.dumps(example)))


def test_unknown_capability_help_is_bad_invocation():
    result = subprocess.run(
        [sys.executable, "-m", "unfold", "call", "not-a-capability", "--help"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 2
    assert "Unknown capability" in result.stderr
