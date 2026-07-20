from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import click

from crm_health import __version__
from crm_health.assess import run_assessment
from crm_health.config import get_connection, load_env, project_root
from crm_health.playbooks import default_playbook_stack, load_playbook_file


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@click.group()
@click.version_option(__version__, prog_name="crm-health")
def main() -> None:
    """CRM Health — Salesforce Data Quality assessment CLI (Phase A)."""


@main.command("assess")
@click.option(
    "--connection",
    "connection_id",
    required=True,
    help="Connection id from configs/connections.yaml",
)
@click.option(
    "--playbook",
    "playbooks",
    multiple=True,
    help="Playbook ref (e.g. salesforce/data_quality_v1). Repeatable. "
    "Default: generic then salesforce DQ playbooks.",
)
@click.option(
    "--connections-file",
    type=click.Path(path_type=Path),
    default=None,
    help="Optional path to connections YAML",
)
@click.option(
    "--out",
    "out_path",
    type=click.Path(path_type=Path),
    default=None,
    help="Write findings/report JSON (profiles + findings only; never raw rows)",
)
@click.option(
    "--reasoning-provider",
    default="noop",
    show_default=True,
    help="Reasoning layer provider (noop = pass findings through unchanged; no LLM calls)",
)
@click.option("--verbose", is_flag=True, help="Debug logging")
def assess_cmd(
    connection_id: str,
    playbooks: tuple[str, ...],
    connections_file: Path | None,
    out_path: Path | None,
    reasoning_provider: str,
    verbose: bool,
) -> None:
    """Connect, describe, sample, profile, evaluate DQ playbooks, write findings JSON."""
    _setup_logging(verbose)
    load_env()
    profile = get_connection(connection_id, connections_file)
    refs = list(playbooks) if playbooks else default_playbook_stack()

    click.echo(f"Running assessment for connection={connection_id} playbooks={refs}")
    report = run_assessment(profile, refs, reasoning_provider=reasoning_provider)

    payload = report.to_dict()
    text = json.dumps(payload, indent=2)

    if out_path is None:
        out_dir = project_root() / "out"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"assessment_{connection_id}.json"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
    click.echo(f"Status: {report.status}")
    click.echo(f"Findings: {len(report.findings)}")
    click.echo(f"Report written to: {out_path}")
    # Also print a short summary to stdout
    for f in report.findings[:20]:
        click.echo(f"  [{f.severity}] {f.rule_id}: {f.message}")
    if len(report.findings) > 20:
        click.echo(f"  ... and {len(report.findings) - 20} more")


@main.command("validate-playbooks")
@click.option("--verbose", is_flag=True)
def validate_playbooks_cmd(verbose: bool) -> None:
    """Validate all playbook YAML files against the JSON schema."""
    _setup_logging(verbose)
    root = project_root() / "playbooks"
    files = sorted(root.glob("**/*.yml")) + sorted(root.glob("**/*.yaml"))
    files = [f for f in files if "schema" not in f.parts]
    if not files:
        click.echo("No playbooks found", err=True)
        sys.exit(1)
    ok = True
    for path in files:
        try:
            pb = load_playbook_file(path, validate=True)
            click.echo(f"OK  {path.relative_to(project_root())} ({pb.id}, {len(pb.rules)} rules)")
        except Exception as exc:  # noqa: BLE001
            ok = False
            click.echo(f"FAIL {path}: {exc}", err=True)
    sys.exit(0 if ok else 1)


@main.command("list-connections")
@click.option(
    "--connections-file",
    type=click.Path(path_type=Path),
    default=None,
)
def list_connections_cmd(connections_file: Path | None) -> None:
    """List configured connection ids."""
    load_env()
    from crm_health.config import load_connections_file

    for conn in load_connections_file(connections_file):
        click.echo(f"{conn.id}\tcrm={conn.crm_type}\tauth={conn.auth.type}\tobjects={conn.objects}")


if __name__ == "__main__":
    main()
