"""EcoSentinel CLI — run API server or dashboard from one command."""
import subprocess
import sys
import click
from rich.console import Console
from rich.panel import Panel

console = Console()


@click.group()
def main():
    """EcoSentinel: AI-powered satellite environmental monitoring."""


@main.command()
@click.option("--host", default="0.0.0.0", help="API host")
@click.option("--port", default=8000, help="API port")
@click.option("--reload", is_flag=True, help="Auto-reload on code change")
def api(host, port, reload):
    """Start the FastAPI REST server."""
    console.print(Panel(
        f"[green]EcoSentinel API[/green]\n"
        f"http://{host}:{port}/docs",
        title="Starting API",
    ))
    args = ["uvicorn", "ecosentinel.api.main:app", f"--host={host}", f"--port={port}"]
    if reload:
        args.append("--reload")
    subprocess.run(args)


@main.command()
def dashboard():
    """Launch the Streamlit dashboard."""
    import os
    from pathlib import Path
    app_path = Path(__file__).parent / "dashboard" / "app.py"
    console.print(Panel("[green]EcoSentinel Dashboard[/green]\nhttp://localhost:8501", title="Starting Dashboard"))
    subprocess.run(["streamlit", "run", str(app_path)])


@main.command("init-db")
def init_db():
    """Initialize the DuckDB database schema."""
    from .database import init_schema
    init_schema()
    console.print("[green]✓[/green] Database initialized.")


@main.command("train-classifier")
@click.option("--samples", default=500, help="Samples per class")
def train_classifier(samples):
    """Train the land cover Random Forest classifier."""
    from .ml.classifier import LandCoverClassifier
    from .config import settings
    settings.ensure_dirs()
    clf = LandCoverClassifier()
    console.print("Training classifier on synthetic spectral library…")
    report = clf.train_on_synthetic(n_samples_per_class=samples)
    clf.save()
    console.print(f"[green]✓[/green] Trained. Overall Accuracy: {report['accuracy']:.2%}")
    console.print(f"Model saved to: {clf.model_path}")


@main.command("check-monitors")
def check_monitors():
    """Check all due Watchtower monitors once and exit (for cron/launchd)."""
    from .monitoring.watchtower import check_due_monitors, list_monitors

    monitors = list_monitors()
    if not monitors:
        console.print("[yellow]No active monitors.[/yellow]")
        return
    console.print(f"Checking {len(monitors)} monitor(s)…")
    results = check_due_monitors()
    if not results:
        console.print("[dim]None were due yet.[/dim]")
    for r in results:
        if r.get("alerted"):
            console.print(f"[red]🚨 ALERT[/red] {r['monitor_id'][:8]} "
                          f"delta {r['delta_pct']}% on {r['scene_date']}")
        else:
            console.print(f"[green]✓[/green] {r['monitor_id'][:8]} {r['status']}")


@main.command("search-scenes")
@click.argument("west", type=float)
@click.argument("south", type=float)
@click.argument("east", type=float)
@click.argument("north", type=float)
@click.option("--start", default="2024-06-01")
@click.option("--end", default="2024-08-31")
@click.option("--cloud", default=20.0)
@click.option("--n", default=5)
def search_scenes_cmd(west, south, east, north, start, end, cloud, n):
    """Search for Sentinel-2 scenes. Args: WEST SOUTH EAST NORTH"""
    from .database import init_schema
    from .ingestion.stac_client import search_scenes
    init_schema()
    console.print(f"Searching scenes: [{west}, {south}, {east}, {north}] | {start} → {end}")
    scenes = search_scenes([west, south, east, north], start, end, cloud, n)
    if not scenes:
        console.print("[yellow]No scenes found.[/yellow]")
        return
    for s in scenes:
        console.print(f"  [cyan]{s.scene_id}[/cyan] | {s.datetime.strftime('%Y-%m-%d')} | ☁️ {s.cloud_cover:.1f}%")
