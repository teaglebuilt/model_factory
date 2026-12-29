"""CLI entrypoint for Model Factory."""

from pathlib import Path

import typer
from model_factory.specs.experiment import ExperimentSpec
from model_factory.specs.modification import ModificationSpec
from rich import print

app = typer.Typer(no_args_is_help=True)


@app.command()
def validate(path: Path) -> None:
    """Validate an experiment specification."""
    spec = ExperimentSpec.from_yaml(path)
    print(f"[green]valid[/green] {spec.metadata.name}")


@app.command()
def show(path: Path) -> None:
    """Render the normalized experiment specification."""
    spec = ExperimentSpec.from_yaml(path)
    print(spec.model_dump_json(indent=2))


@app.command()
def validate_modification(path: Path) -> None:
    """Validate a training-free modification specification."""
    spec = ModificationSpec.from_yaml(path)
    config = spec.config_path(path)
    if not config.exists():
        raise typer.BadParameter(f"modifier config not found: {config}")
    print(
        f"[green]valid[/green] {spec.metadata.name} "
        f"({spec.modifier.tool} {spec.modifier.version} -> {spec.source.model_id})"
    )


@app.command()
def show_modification(path: Path) -> None:
    """Render the normalized modification specification."""
    spec = ModificationSpec.from_yaml(path)
    print(spec.model_dump_json(indent=2))


if __name__ == "__main__":
    app()
