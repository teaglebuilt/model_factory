from pathlib import Path

import pytest
from model_factory.specs.modification import (
    AcceptanceSpec,
    ModificationSpec,
    ScoreThreshold,
    SourceModel,
)
from pydantic import ValidationError

CATALOG = Path(__file__).resolve().parents[3] / "catalog" / "modifiers" / "heretic"
SPEC = CATALOG / "modification.qwen35-4b.yaml"


def test_qwen35_heretic_modification_loads() -> None:
    spec = ModificationSpec.from_yaml(SPEC)

    assert spec.kind == "Modification"
    assert spec.metadata.name == "qwen35-4b-heretic"
    assert spec.source.model_id == "Qwen/Qwen3.5-4B"
    assert spec.source.architecture == "qwen3_5"
    assert spec.modifier.tool == "heretic"
    assert spec.outputs.served_as == "qwen35-4b-heretic"


def test_modifier_config_is_present_next_to_the_spec() -> None:
    spec = ModificationSpec.from_yaml(SPEC)
    assert spec.config_path(SPEC).exists()


def test_run_fits_the_declared_vram_budget() -> None:
    """Qwen3.5-4B is 8.68 GiB of bf16 weights; the run has to fit the 4070 SUPER."""
    spec = ModificationSpec.from_yaml(SPEC)
    assert spec.runtime.vram_gib >= 12
    assert spec.runtime.exclusive_gpu is True


def test_source_rejects_mutable_revision() -> None:
    with pytest.raises(ValidationError):
        SourceModel(model_id="Qwen/Qwen3.5-4B", revision="main", architecture="qwen3_5")


def test_threshold_requires_a_bound() -> None:
    with pytest.raises(ValidationError):
        ScoreThreshold(score="Refusals")


def test_acceptance_requires_at_least_one_threshold() -> None:
    with pytest.raises(ValidationError):
        AcceptanceSpec(thresholds=[])
