"""CLI.md must document every CLI command and option.

Fails when a command or flag is added to loadpull.cli without updating CLI.md.
"""

from pathlib import Path

import typer.main

from loadpull.cli import app

CLI_MD = Path(__file__).resolve().parents[2] / "CLI.md"


def _commands():
    group = typer.main.get_command(app)
    return group.commands.items()


def test_cli_md_exists():
    assert CLI_MD.is_file()


def test_every_command_has_a_section():
    text = CLI_MD.read_text(encoding="utf-8")
    missing = [n for n, _ in _commands() if f"## loadpull {n}" not in text]
    assert not missing, f"CLI.md missing sections for: {missing}"


def test_every_option_is_documented():
    text = CLI_MD.read_text(encoding="utf-8")
    missing = []
    for name, cmd in _commands():
        for param in cmd.params:
            for opt in getattr(param, "opts", []):
                if opt.startswith("-") and f"`{opt}`" not in text:
                    missing.append(f"{name} {opt}")
    assert not missing, f"CLI.md missing options: {missing}"
