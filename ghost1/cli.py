"""Minimal Ghost 1.0 CLI for case-file commands and local ingest.

List, show, export, import, delete, and ingest match the public case-file
contract. Other commands report that they are not in this slice yet.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import click
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm
from rich.table import Table

from ghost1.config import ConfigError
from ghost1.domain import IMPORT_REQUIRED_KEYS, Case, case_id_text, is_safe_case_id
from ghost1.ingest import IngestError, ingest_file
from ghost1.runtime import Runtime, build_runtime

console = Console()

SLICE_MESSAGE = "This command is not in the ghost1 storage slice yet."


def _runtime() -> Runtime:
    return build_runtime(os.environ)


def _init_store(runtime: Runtime) -> None:
    runtime.store.init()


def _find_case(runtime: Runtime, investigation_id: str) -> Case | str | None:
    found = runtime.store.get(investigation_id)
    if found is not None:
        return found
    matches = [item for item in runtime.store.list(limit=500) if item.id.startswith(investigation_id)]
    if len(matches) == 1:
        return runtime.store.get(matches[0].id)
    if len(matches) > 1:
        return "ambiguous"
    return None


def _require_case(runtime: Runtime, investigation_id: str) -> Case:
    found = _find_case(runtime, investigation_id)
    if found is None:
        raise click.ClickException(f"No investigation found for '{investigation_id}'")
    if found == "ambiguous":
        raise click.ClickException(f"Investigation prefix '{investigation_id}' is ambiguous")
    assert isinstance(found, Case)
    return found


def _load_case_file(case_file: Path) -> Any:
    try:
        text = case_file.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise click.ClickException(f"Invalid JSON case file: {exc}") from exc
    except OSError as exc:
        raise click.ClickException(f"Could not read case file: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise click.ClickException(f"Invalid JSON case file: {exc}") from exc


def _validate_import_payload(case_data: Any) -> dict[str, Any]:
    if not isinstance(case_data, dict):
        missing = ", ".join(sorted(IMPORT_REQUIRED_KEYS))
        raise click.ClickException(f"Invalid Ghost case file; missing: {missing}")

    missing = sorted(set(IMPORT_REQUIRED_KEYS) - set(case_data))
    if missing:
        raise click.ClickException(f"Invalid Ghost case file; missing: {', '.join(missing)}")

    if "completed_at" not in case_data:
        raise click.ClickException("Invalid Ghost case file; missing: completed_at")

    if not is_safe_case_id(case_data["id"]):
        raise click.ClickException(
            "Invalid Ghost case file; id must be a single file name "
            "(no path separators, '.' or '..'). Nothing was imported."
        )

    payload = {
        "id": case_id_text(case_data["id"]),
        "target": case_data["target"],
        "input_type": case_data["input_type"],
        "status": case_data["status"],
        "started_at": case_data["started_at"],
        "completed_at": case_data["completed_at"],
        "scope": case_data.get("scope", "") or "",
        "authorized_use": bool(case_data.get("authorized_use", False)),
        "summary": case_data.get("summary", "") or "",
        "risk_score": case_data.get("risk_score", 0.0) or 0.0,
        "errors": case_data.get("errors", []) if isinstance(case_data.get("errors", []), list) else [],
        "findings": case_data.get("findings", {}) if isinstance(case_data.get("findings", {}), dict) else {},
    }
    return payload


@click.group()
def cli() -> None:
    """Ghost — local authorized OSINT case files + provenance."""


@cli.command(name="list")
@click.option("--limit", default=10, show_default=True, help="Maximum investigations to show")
@click.option("--offset", default=0, show_default=True, help="Pagination offset")
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable JSON")
def list_cases(limit: int, offset: int, as_json: bool) -> None:
    """List saved investigation case files."""
    runtime = _runtime()
    _init_store(runtime)
    investigations = runtime.store.list(limit=limit, offset=offset)
    payload = [item.to_dict() for item in investigations]

    if as_json:
        click.echo(json.dumps(payload, indent=2, default=str))
        return

    table = Table(title="Ghost Investigations", box=box.ROUNDED, border_style="green")
    table.add_column("ID", overflow="fold")
    table.add_column("Target", style="bold")
    table.add_column("Type")
    table.add_column("Status")
    table.add_column("Risk")
    table.add_column("Authorized")
    table.add_column("Scope", overflow="fold")

    for inv in payload:
        table.add_row(
            str(inv.get("id", ""))[:8],
            str(inv.get("target", "")),
            str(inv.get("input_type", "")),
            str(inv.get("status", "")),
            f"{float(inv.get('risk_score') or 0):.0%}",
            "yes" if inv.get("authorized_use") else "no",
            str(inv.get("scope", "")),
        )

    if payload:
        console.print(table)
    else:
        console.print("[dim]No saved investigations yet.[/dim]")


@cli.command()
@click.argument("investigation_id")
@click.option("--json", "as_json", is_flag=True, help="Emit full machine-readable JSON")
def show(investigation_id: str, as_json: bool) -> None:
    """Show one saved investigation by full ID or unique prefix."""
    runtime = _runtime()
    _init_store(runtime)
    investigation = _require_case(runtime, investigation_id)
    payload = investigation.to_dict()

    if as_json:
        click.echo(json.dumps(payload, indent=2, default=str))
        return

    console.print(
        Panel(
            f"[bold green]ID:[/bold green] {payload['id']}\n"
            f"[bold green]Target:[/bold green] {payload['target']}\n"
            f"[bold green]Type:[/bold green] {payload['input_type']}\n"
            f"[bold green]Status:[/bold green] {payload['status']}\n"
            f"[bold green]Risk:[/bold green] {float(payload.get('risk_score') or 0):.0%}\n"
            f"[bold green]Authorized:[/bold green] {'yes' if payload.get('authorized_use') else 'no'}\n"
            f"[bold green]Scope:[/bold green] {payload.get('scope', '')}",
            title="[bold green]CASE FILE[/bold green]",
            border_style="green",
        )
    )

    if payload.get("summary"):
        console.print(Panel(payload["summary"], title="Summary", border_style="green"))

    graph = runtime.store.graph(investigation.id)
    nodes = 0 if graph is None else len(graph.nodes)
    links = 0 if graph is None else len(graph.links)
    console.print(f"[dim]Findings modules:[/dim] {', '.join(sorted(payload.get('findings', {}).keys())) or 'none'}")
    console.print(f"[dim]Graph:[/dim] {nodes} nodes, {links} links")


@cli.command(name="export")
@click.argument("investigation_id")
@click.option("--output", "-o", type=click.Path(dir_okay=False, path_type=Path), help="Destination JSON file")
def export_case(investigation_id: str, output: Path | None) -> None:
    """Export one saved investigation as a portable JSON case file."""
    runtime = _runtime()
    _init_store(runtime)
    investigation = _require_case(runtime, investigation_id)
    payload = investigation.to_dict()

    if output is None:
        if not is_safe_case_id(investigation.id):
            raise click.ClickException(
                f"Case id {investigation.id!r} is not a safe file name. Pass --output to choose where to write the export."
            )
        output = Path(f"ghost-case-{investigation.id}.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    console.print(f"[green]Exported case[/green] {investigation.id} [dim]to[/dim] {output}")


@cli.command(name="import")
@click.argument("case_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--replace", is_flag=True, help="Replace an existing case with the same investigation ID")
def import_case(case_file: Path, replace: bool) -> None:
    """Import a portable JSON case file into the local SQLite store."""
    runtime = _runtime()
    _init_store(runtime)
    payload = _validate_import_payload(_load_case_file(case_file))

    existing = runtime.store.get(payload["id"])
    if existing and not replace:
        raise click.ClickException(f"Case {payload['id']} already exists. Re-run with --replace to overwrite it.")

    runtime.store.save_case(payload)
    console.print(f"[green]Imported case[/green] {payload['id']} [dim]from[/dim] {case_file}")


@cli.command(name="delete")
@click.argument("investigation_id")
@click.option("--yes", is_flag=True, help="Skip confirmation prompt")
def delete_case(investigation_id: str, yes: bool) -> None:
    """Delete one saved investigation case file."""
    runtime = _runtime()
    _init_store(runtime)
    investigation = _require_case(runtime, investigation_id)

    if not yes and not Confirm.ask(f"Delete case {investigation.id} for {investigation.target}?", default=False):
        console.print("[dim]Delete cancelled.[/dim]")
        return

    if runtime.store.delete(investigation.id):
        console.print(f"[green]Deleted case[/green] {investigation.id}")
    else:
        raise click.ClickException(f"Could not delete case {investigation.id}")


def _not_in_slice() -> None:
    raise click.ClickException(SLICE_MESSAGE)


@cli.command()
@click.argument("target", required=False)
def investigate(target: str | None) -> None:
    """Investigation is not available in this storage slice."""
    _not_in_slice()


@cli.command()
def interactive() -> None:
    """Interactive mode is not available in this storage slice."""
    _not_in_slice()


@cli.command()
@click.option("--json", "as_json", is_flag=True)
def doctor(as_json: bool) -> None:
    """Doctor is not available in this storage slice."""
    _not_in_slice()


@cli.command()
@click.argument("source_file", metavar="FILE", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--tool", type=click.Choice(["sherlock", "maigret", "holehe"]), required=True)
@click.option(
    "--case",
    default=None,
    help="Existing case id, unique id prefix, or target name. Unknown names create a case.",
)
@click.option(
    "--scope", default="authorized tool ingest", show_default=True, help="Scope stored when a new case is created"
)
@click.option("--authorized", is_flag=True, help="Record the case as an authorized investigation")
def ingest(source_file: Path, tool: str, case: str | None, scope: str, authorized: bool) -> None:
    """Import a local Sherlock, Maigret, or Holehe report into a case file.

    Reads the file only. Does not fetch URLs, spawn the other tool, or run investigate.
    """
    runtime = _runtime()
    _init_store(runtime)
    try:
        result = ingest_file(
            source_file,
            tool,
            runtime.store,
            case=case,
            scope=scope,
            authorized_use=authorized,
        )
    except IngestError as exc:
        raise click.ClickException(f"{exc} Nothing was imported.") from exc

    action = "Created case" if result.created else "Updated case"
    console.print(
        f"[green]{action}[/green] {result.investigation['id']} "
        f"[dim]target[/dim] {result.investigation['target']} "
        f"[dim]records[/dim] {result.imported_records} "
        f"[dim]sha256[/dim] {result.source_sha256}"
    )


def main() -> None:
    try:
        cli(standalone_mode=False)
    except ConfigError as exc:
        click.echo(str(exc), err=True)
        raise SystemExit(1) from None
    except click.ClickException as exc:
        exc.show()
        raise SystemExit(exc.exit_code) from None
    except click.exceptions.Abort:
        raise SystemExit(1) from None
    except click.exceptions.Exit as exc:
        raise SystemExit(exc.exit_code) from None


if __name__ == "__main__":
    main()
