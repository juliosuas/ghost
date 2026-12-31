"""Ghost 1.0 CLI for investigations, doctor, case files, and local ingest."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import click
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.prompt import Confirm, Prompt
from rich.table import Table
from rich.tree import Tree

from ghost.config import ConfigError
from ghost.doctor import has_error, run_doctor_checks, summarize_doctor_checks
from ghost.domain import IMPORT_REQUIRED_KEYS, Case, InvestigationRequest, case_id_text, is_safe_case_id
from ghost.ingest import IngestError, ingest_file
from ghost.investigate import investigate as run_investigation
from ghost.investigate import parse_module_list, resolve_input_type, select_modules
from ghost.runtime import Runtime, build_runtime

console = Console()

BANNER = r"""
 ██████╗ ██╗  ██╗ ██████╗ ███████╗████████╗
██╔════╝ ██║  ██║██╔═══██╗██╔════╝╚══██╔══╝
  ██║  ███╗███████║██║   ██║███████╗   ██║
  ██║   ██║██╔══██║██║   ██║╚════██║   ██║
  ╚██████╔╝██║  ██║╚██████╔╝███████║   ██║
   ╚═════╝ ╚═╝  ╚═╝ ╚═════╝ ╚══════╝   ╚═╝
     Local OSINT case files + provenance
""".strip("\n")

DISCLAIMER = (
    "LEGAL DISCLAIMER: This tool is for authorized use only. Unauthorized "
    "surveillance, stalking, or privacy violation is illegal. You are solely "
    "responsible for lawful use."
)

DEFAULT_SCOPE = "authorized CLI investigation"


def _runtime() -> Runtime:
    return build_runtime(os.environ)


def _init_store(runtime: Runtime) -> None:
    runtime.store.init()


def _print_banner() -> None:
    console.print(Panel(BANNER, border_style="green"))
    console.print(Panel(DISCLAIMER, border_style="yellow"))


def _create_progress() -> Progress:
    return Progress(
        SpinnerColumn(style="green"),
        TextColumn("[bold green]{task.description}"),
        BarColumn(bar_width=30, style="green", complete_style="bold green"),
        TextColumn("[dim]{task.fields[status]}"),
        TimeElapsedColumn(),
        console=console,
    )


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


def _print_findings(findings: dict[str, Any]) -> None:
    tree = Tree("Investigation Findings")
    for name in sorted(findings):
        branch = tree.add(name)
        payload = findings[name]
        if isinstance(payload, dict):
            for key, value in payload.items():
                branch.add(f"{key}: {value}")
        else:
            branch.add(str(payload))
    console.print(tree)


def _execute_investigation(
    *,
    target: str,
    input_type: str,
    modules: str | None,
    output: str | None,
    report_format: str,
    no_ai: bool,
    scope: str,
    authorized: bool,
) -> None:
    runtime = _runtime()
    _init_store(runtime)
    request = InvestigationRequest(
        target=target,
        input_type=input_type or "auto",
        modules=parse_module_list(modules),
        scope=scope or DEFAULT_SCOPE,
        authorized_use=authorized,
        use_ai=not no_ai,
    )
    resolved_type = resolve_input_type(request.target, request.input_type)
    selected = select_modules(request, runtime.collectors, runtime.config.enabled_modules)
    ai_label = "disabled" if no_ai else "enabled when configured"
    _print_banner()
    console.print(
        Panel(
            f"TARGET: {request.target}\n"
            f"TYPE: {input_type or resolved_type}\n"
            f"MODULES: {modules if modules else (', '.join(selected) or 'none')}\n"
            f"AI: {ai_label}\n"
            f"SCOPE: {request.scope}\n"
            f"AUTHORIZED: {'yes' if authorized else 'not acknowledged'}",
            title="INVESTIGATION STARTING",
            border_style="green",
        )
    )
    with _create_progress() as progress:
        main_task = progress.add_task("Investigation", total=100, status="initializing...")
        stage_tasks: dict[str, Any] = {}

        def on_progress(stage: str, detail: str) -> None:
            if stage == "collector":
                progress.update(main_task, status=detail)
                return
            if stage not in stage_tasks:
                stage_tasks[stage] = progress.add_task(f"  {stage}", total=100, status=detail)
            completed = 100 if detail.endswith(" complete") else 50
            progress.update(stage_tasks[stage], completed=completed, status=detail)
            done_count = sum(1 for task_id in stage_tasks.values() if progress.tasks[task_id].completed >= 100)
            total_stages = max(len(stage_tasks), 1)
            progress.update(
                main_task,
                completed=int(done_count / total_stages * 90),
                status=f"{done_count}/{total_stages} modules",
            )

        result = run_investigation(request, runtime.collectors, runtime.config, progress=on_progress)
        for task_id in stage_tasks.values():
            progress.update(task_id, completed=100)
        progress.update(main_task, completed=100, status="Complete!")
    payload = result.to_dict()
    console.print(Panel(result.summary, title="EXECUTIVE SUMMARY", border_style="green"))
    console.print(Panel(f"Risk Score: {result.risk_score:.0%}", border_style="green"))
    _print_findings(payload.get("findings") or {})
    written = runtime.reporter.generate(result, report_format or "html", output)
    console.print(Panel(f"Report saved to: {written}", border_style="green"))


def _interactive_loop() -> None:
    _print_banner()
    choices = {
        "1": ("username", None),
        "2": ("email", None),
        "3": ("phone", None),
        "4": ("domain", None),
        "5": ("image", None),
        "6": ("auto", None),
        "7": ("auto", "custom"),
    }
    while True:
        console.print(Panel("INVESTIGATION MENU", border_style="green"))
        console.print("  [1]      Username Investigation")
        console.print("  [2]      Email Investigation")
        console.print("  [3]      Phone Number Investigation")
        console.print("  [4]      Domain Investigation")
        console.print("  [5]      Image Analysis")
        console.print("  [6]      Full Investigation (all modules)")
        console.print("  [7]      Custom Module Selection")
        console.print("  [0]      Exit")
        option = Prompt.ask("Select option", choices=["0", "1", "2", "3", "4", "5", "6", "7"], default="1")
        if option == "0":
            return
        target = Prompt.ask("Enter target")
        if not target.strip():
            console.print("[dim]Target is required.[/dim]")
            continue
        input_type, mode = choices[option]
        modules = None
        if mode == "custom":
            runtime = _runtime()
            enabled = ", ".join(runtime.config.enabled_modules)
            console.print(f"Enabled modules: {enabled}")
            modules = Prompt.ask("Comma-separated modules")
        report_format = Prompt.ask(
            "Report format",
            choices=["html", "pdf", "json", "markdown"],
            default="html",
        )
        if not Confirm.ask(f"Start investigation on {target.strip()}?", default=True):
            continue
        _execute_investigation(
            target=target.strip(),
            input_type=input_type,
            modules=modules,
            output=None,
            report_format=report_format,
            no_ai=False,
            scope=DEFAULT_SCOPE,
            authorized=False,
        )


@click.group(invoke_without_command=True)
@click.option("-t", "--target", default=None, help="Investigation target")
@click.option("-T", "--type", "input_type", default="auto", help="Input type: username/email/phone/domain/image/auto")
@click.option("-m", "--modules", default=None, help="Comma-separated modules to run")
@click.option("-o", "--output", default=None, help="Output file path")
@click.option("-f", "--format", "report_format", default="html", help="Report format: html/pdf/json/markdown")
@click.option("--no-ai", is_flag=True, help="Disable OpenAI calls and use deterministic heuristic analysis")
@click.option("--scope", default=DEFAULT_SCOPE, help="Authorized scope/purpose recorded in report provenance")
@click.option("--authorized", is_flag=True, help="Acknowledge this investigation is authorized")
@click.pass_context
def cli(
    ctx: click.Context,
    target: str | None,
    input_type: str,
    modules: str | None,
    output: str | None,
    report_format: str,
    no_ai: bool,
    scope: str,
    authorized: bool,
) -> None:
    """Ghost — local authorized OSINT case files + provenance."""
    if ctx.invoked_subcommand is not None:
        return
    if target:
        _execute_investigation(
            target=target,
            input_type=input_type,
            modules=modules,
            output=output,
            report_format=report_format,
            no_ai=no_ai,
            scope=scope,
            authorized=authorized,
        )
        return
    _interactive_loop()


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


@cli.command()
@click.argument("target")
@click.option("-T", "--type", "input_type", default="auto", help="Input type: username/email/phone/domain/image/auto")
@click.option("-m", "--modules", default=None, help="Comma-separated modules")
@click.option("-o", "--output", default=None, help="Output file path")
@click.option("-f", "--format", "report_format", default="html", help="Report format: html/pdf/json/markdown")
@click.option("--no-ai", is_flag=True, help="Disable OpenAI calls and use deterministic heuristic analysis")
@click.option(
    "--scope", default=DEFAULT_SCOPE, show_default=True, help="Authorized scope/purpose recorded in report provenance"
)
@click.option("--authorized", is_flag=True, help="Acknowledge this investigation is authorized")
def investigate(
    target: str,
    input_type: str,
    modules: str | None,
    output: str | None,
    report_format: str,
    no_ai: bool,
    scope: str,
    authorized: bool,
) -> None:
    """Run an investigation on a target."""
    _execute_investigation(
        target=target,
        input_type=input_type,
        modules=modules,
        output=output,
        report_format=report_format,
        no_ai=no_ai,
        scope=scope,
        authorized=authorized,
    )


@cli.command()
def interactive() -> None:
    """Launch interactive investigation mode."""
    _interactive_loop()


@cli.command()
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable readiness JSON")
def doctor(as_json: bool) -> None:
    """Check local Ghost configuration, optional capabilities, and exposure gates.

    Fail-closed (exit 1, JSON ok=false) when:

    \b
      GHOST_SECRET_KEY  missing or equal to ghost-dev-key / example placeholders
      GHOST_HOST        set to anything other than 127.0.0.1 or localhost
                        (unset is OK for CLI-only; 0.0.0.0 / public binds fail)
      GHOST_API_TOKEN   empty (API readiness)
      GHOST_CORS_ORIGINS wildcard '*' or any non-loopback origin

    These gates do not block CLI-only `investigate --authorized --no-ai`,
    which never starts Flask.
    """
    try:
        runtime = _runtime()
    except ConfigError as exc:
        if as_json:
            payload = {
                "ok": False,
                "error_count": 1,
                "warning_count": 0,
                "checks": [
                    {
                        "name": "database",
                        "ok": False,
                        "detail": str(exc),
                        "severity": "error",
                    }
                ],
            }
            click.echo(json.dumps(payload, indent=2))
        else:
            click.echo(str(exc), err=True)
        raise SystemExit(1) from None

    checks = run_doctor_checks(runtime, runtime.environ)
    summary = summarize_doctor_checks(checks)
    if as_json:
        click.echo(json.dumps(summary.to_dict(), indent=2))
    else:
        _print_banner()
        table = Table(title="Ghost Doctor", box=box.ROUNDED, border_style="green")
        table.add_column("Check")
        table.add_column("Status")
        table.add_column("Detail", overflow="fold")
        for check in checks:
            if check.ok:
                status = "OK"
            elif check.severity == "warn":
                status = "WARN"
            else:
                status = "FAIL"
            table.add_row(check.name, status, check.detail)
        console.print(table)
    if has_error(checks):
        raise SystemExit(1)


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
