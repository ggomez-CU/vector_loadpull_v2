"""
loadpull CLI entry point.

Commands:
    loadpull init <project_name>   — scaffold a new project folder
    loadpull run <test> --bench    — run a test script
    loadpull archive               — compress and archive the project
"""

from __future__ import annotations

import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import typer

app = typer.Typer(
    name="loadpull",
    help="Vector load-pull test framework",
    add_completion=False,
)


# ── loadpull init ─────────────────────────────────────────────────────────────

@app.command()
def init(
    name: str = typer.Argument(..., help="Project folder name to create"),
):
    """Scaffold a new loadpull project folder."""
    project = Path(name).resolve()

    if project.exists():
        typer.echo(f"Error: '{project}' already exists.", err=True)
        raise typer.Exit(1)

    # Create directory structure
    (project / "benches").mkdir(parents=True)
    (project / "tests").mkdir()
    (project / "calfiles").mkdir()
    (project / "runs").mkdir()

    # loadpull.yaml
    (project / "loadpull.yaml").write_text(
        f"name: {name}\n"
        f"default_bench: benches/example_bench.yaml\n"
        f"runs_dir: runs/\n"
        f"calfiles_dir: calfiles/\n"
    )

    # Example bench YAML
    (project / "benches" / "example_bench.yaml").write_text(
        "name: Example Bench\n\n"
        "instruments:\n"
        "  vna:\n"
        "    driver: ZVA\n"
        "    resource: \"TCPIP0::192.168.1.10::5025::SOCKET\"\n"
        "    timeout_s: 10.0\n\n"
        "  drain_supply:\n"
        "    driver: N6705C\n"
        "    resource: \"GPIB::5::INSTR\"\n"
        "    channel: 1\n\n"
        "  gate_supply:\n"
        "    driver: N6705C\n"
        "    resource: \"GPIB::5::INSTR\"\n"
        "    channel: 2\n\n"
        "timing:\n"
        "  seconds_per_point: 2.0\n"
    )

    # Example test script
    (project / "tests" / "example_test.py").write_text(
        '"""\nExample load-pull test script.\nReplace with your own measurement logic.\n"""\n\n'
        "import time\n"
        "from loadpull import TestContext\n"
        "from loadpull.instruments.vna.interface import VNA\n"
        "from loadpull.instruments.power_supply.interface import PowerSupply\n\n"
        "METADATA = {\n"
        '    "name": "Example Test",\n'
        '    "author": "",\n'
        "}\n\n"
        "DRAIN_CH      = 1\n"
        "GATE_CH       = 2\n"
        "DRAIN_VOLTAGE = 3.0\n"
        "GATE_BIAS     = -0.5\n"
        "GATE_PINCHOFF = -2.0\n"
        "RF_POWER      = -10.0\n\n\n"
        "def run(ctx: TestContext, vna: VNA, drain_supply: PowerSupply, gate_supply: PowerSupply):\n"
        "    gate_supply.set_voltage(GATE_PINCHOFF)\n"
        "    gate_supply.set_output(True)\n"
        "    drain_supply.set_voltage(DRAIN_VOLTAGE)\n"
        "    drain_supply.set_output(True)\n"
        "    gate_supply.set_voltage(GATE_BIAS)\n\n"
        "    vna.set_power(RF_POWER)\n"
        "    vna.set_rf_output(True)\n\n"
        "    for freq in ctx.sweep(1e9, 6e9, steps=11):\n"
        "        sp = vna.measure_sparams(freq)\n"
        "        ctx.record('sparams',\n"
        "            freq_hz=freq,\n"
        "            S11=sp.s11,\n"
        "            S21=sp.s21,\n"
        "        )\n\n\n"
        "def shutdown(vna: VNA, drain_supply: PowerSupply, gate_supply: PowerSupply):\n"
        "    vna.set_rf_output(False)\n"
        "    gate_supply.set_voltage(GATE_PINCHOFF)\n"
        "    time.sleep(0.1)\n"
        "    drain_supply.set_voltage(0.0)\n"
        "    time.sleep(0.1)\n"
        "    drain_supply.set_output(False)\n"
        "    gate_supply.set_output(False)\n"
    )

    # Copy PROJECT_CLAUDE.md → CLAUDE.md so Claude has context in the project folder
    src_claude = Path(__file__).parent.parent.parent / "PROJECT_CLAUDE.md"
    if src_claude.exists():
        shutil.copy(src_claude, project / "CLAUDE.md")

    typer.echo(f"\nCreated project: {project}")
    typer.echo(f"\n  {name}/")
    typer.echo(f"    loadpull.yaml")
    typer.echo(f"    benches/example_bench.yaml")
    typer.echo(f"    tests/example_test.py")
    typer.echo(f"    calfiles/")
    typer.echo(f"    runs/")
    if src_claude.exists():
        typer.echo(f"    CLAUDE.md")
    typer.echo(f"\nNext steps:")
    typer.echo(f"  cd {name}")
    typer.echo(f"  Edit benches/example_bench.yaml with your instrument addresses")
    typer.echo(f"  loadpull run tests/example_test.py --bench benches/example_bench.yaml --mock")


# ── loadpull run ──────────────────────────────────────────────────────────────

@app.command()
def run(
    test_file:  str        = typer.Argument(...,  help="Path to test script (.py)"),
    bench:      str | None = typer.Option(None,   "--bench", "-b", help="Path to bench YAML (not required with --mock)"),
    mock:       bool       = typer.Option(False,  "--mock",        help="Use mock instruments (no hardware)"),
    force:      bool       = typer.Option(False,  "--force", "-f", help="Skip preflight confirmation"),
    runs_dir:   str        = typer.Option("runs", "--runs-dir",    help="Directory for run output"),
    gui:        bool       = typer.Option(False,  "--gui",         help="Open live plot in browser"),
    verbose:    bool       = typer.Option(False,  "--verbose", "-v", help="Show server logs (GUI mode)"),
):
    """Run a test script against a bench."""
    if bench is None and not mock:
        typer.echo("Error: --bench is required unless --mock is set.", err=True)
        raise typer.Exit(1)

    from loadpull.core.runner import run_test

    backend = None
    if gui:
        from loadpull.gui.dash_backend import DashBackend
        backend = DashBackend(verbose=verbose)

    try:
        run_test(
            test_path  = test_file,
            bench_path = bench,
            runs_dir   = Path(runs_dir).resolve(),
            mock       = mock,
            force      = force,
            backend    = backend,
        )
    except Exception as e:
        typer.echo(f"\nError: {e}", err=True)
        raise typer.Exit(1)


# ── loadpull archive ──────────────────────────────────────────────────────────

@app.command()
def archive(
    clean: bool = typer.Option(
        False, "--clean",
        help="Delete the original project folder after archiving"
    ),
):
    """Compress the current project folder into a timestamped zip archive.

    Run from inside the project directory. Any incomplete runs (with
    wal.jsonl present) are consolidated to NetCDF before archiving.
    """
    project_dir = Path.cwd().resolve()
    yaml_file   = project_dir / "loadpull.yaml"

    if not yaml_file.exists():
        typer.echo(
            "Error: loadpull.yaml not found. "
            "Run this command from inside a loadpull project folder.",
            err=True,
        )
        raise typer.Exit(1)

    # Check for active runs
    runs_dir = project_dir / "runs"
    if runs_dir.exists():
        incomplete = [
            r for r in runs_dir.iterdir()
            if r.is_dir() and (r / "wal.jsonl").exists()
        ]
        if incomplete:
            typer.echo(
                f"Warning: {len(incomplete)} incomplete run(s) found. "
                "Consolidating WAL files before archiving..."
            )
            from loadpull.core.results import consolidate_wal
            for run_dir in incomplete:
                count = consolidate_wal(run_dir)
                (run_dir / "wal.jsonl").unlink(missing_ok=True)
                typer.echo(f"  Consolidated {run_dir.name} ({count} points)")

    # Build archive name
    timestamp    = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    project_name = project_dir.name
    archive_path = project_dir.parent / f"{project_name}_{timestamp}.zip"

    typer.echo(f"Archiving {project_dir} → {archive_path}")

    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in project_dir.rglob("*"):
            if file.is_file():
                zf.write(file, file.relative_to(project_dir.parent))

    size_mb = archive_path.stat().st_size / (1024 * 1024)
    typer.echo(f"Done. Archive size: {size_mb:.1f} MB")
    typer.echo(f"  {archive_path}")

    if clean:
        answer = typer.prompt(
            f"\nDelete original folder '{project_dir}'? [y/n]"
        )
        if answer.strip().lower() == "y":
            shutil.rmtree(project_dir)
            typer.echo(f"Deleted {project_dir}")
        else:
            typer.echo("Skipped deletion.")


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app()
