from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from model_factory.specs.experiment import Metadata, ResourceSpec
from pydantic import BaseModel, ConfigDict, Field, model_validator

MUTABLE_REVISIONS = {"main", "master", "latest", "head"}


class SourceModel(BaseModel):
    """Published checkpoint a modification is applied to."""

    model_config = ConfigDict(frozen=True)

    model_id: str = Field(description="Hugging Face model id, e.g. Qwen/Qwen3.5-4B.")
    revision: str = Field(min_length=7, description="Immutable commit sha on the source repo.")
    architecture: str = Field(description="config.json model_type, e.g. qwen3_5.")
    parameter_count: str | None = None

    @model_validator(mode="after")
    def reject_mutable_revisions(self) -> SourceModel:
        if self.revision.lower() in MUTABLE_REVISIONS:
            raise ValueError("source model revisions must be immutable")
        return self


class ModifierSpec(BaseModel):
    """Training-free weight modifier and the settings file it is driven by."""

    tool: Literal["heretic"]
    version: str = Field(description="Pinned tool version; must match the runner image.")
    config: str = Field(description="Settings file, relative to this spec.")
    objective: str = Field(
        default="decensored",
        description="Heretic modified_model_type; names the behaviour being changed.",
    )
    quantization: Literal["none", "bnb_4bit"] = "none"


class ScoreThreshold(BaseModel):
    """Bound on one Heretic scorer, checked against the selected trial."""

    score: str
    maximum: float | None = None
    minimum: float | None = None

    @model_validator(mode="after")
    def require_one_bound(self) -> ScoreThreshold:
        if self.maximum is None and self.minimum is None:
            raise ValueError("a threshold needs either a maximum or a minimum")
        return self


class AcceptanceSpec(BaseModel):
    """Trial selection gate. A run that satisfies none of these is not promotable."""

    thresholds: list[ScoreThreshold] = Field(min_length=1)
    baseline_required: bool = True


class ModificationOutput(BaseModel):
    uri: str = Field(description="Destination the modified weights are written to.")
    format: Literal["safetensors"] = "safetensors"
    max_shard_size: str = "5GB"
    served_as: str | None = Field(
        default=None,
        description="vLLM model profile that serves this artifact, when one exists.",
    )


class ModificationRuntime(BaseModel):
    queue: str = "gpu"
    resources: ResourceSpec = Field(default_factory=ResourceSpec)
    vram_gib: int = Field(description="VRAM available to the run; sizing is checked against it.")
    exclusive_gpu: bool = Field(
        default=True,
        description="Whether serving workloads must be drained off the GPU first.",
    )


class ModificationSpec(BaseModel):
    """A training-free modification of a published checkpoint.

    Distinct from ExperimentSpec: there is no dataset to tokenize, no tokenizer to
    train and no architecture to define, because the weights already exist. The
    prompt datasets a modifier needs belong to the modifier's own settings file.
    """

    schema_version: Literal["v1"] = "v1"
    kind: Literal["Modification"] = "Modification"
    metadata: Metadata
    source: SourceModel
    modifier: ModifierSpec
    runtime: ModificationRuntime
    acceptance: AcceptanceSpec
    outputs: ModificationOutput

    @classmethod
    def from_yaml(cls, path: str | Path) -> ModificationSpec:
        with Path(path).open("r", encoding="utf-8") as handle:
            return cls.model_validate(yaml.safe_load(handle))

    def config_path(self, spec_path: str | Path) -> Path:
        """Resolve the modifier settings file relative to the spec that names it."""
        return Path(spec_path).parent / self.modifier.config
