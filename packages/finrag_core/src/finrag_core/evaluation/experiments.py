"""Reproducible benchmark arms for retrieval and agentic comparisons."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

RetrievalMode = Literal["dense", "bm25", "hybrid"]
ResearchStrategy = Literal["single_step", "agentic"]


class BenchmarkExperiment(BaseModel):
    experiment_id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=200)
    retrieval_mode: RetrievalMode
    rerank: bool
    verify_evidence: bool
    research_strategy: ResearchStrategy
    required_services: list[str]

    model_config = ConfigDict(extra="forbid", frozen=True)


class ExperimentComparison(BaseModel):
    comparison_id: str = Field(min_length=1, max_length=120)
    baseline_experiment: str = Field(min_length=1, max_length=120)
    candidate_experiment: str = Field(min_length=1, max_length=120)

    model_config = ConfigDict(extra="forbid", frozen=True)


class ExperimentPlan(BaseModel):
    schema_version: int = Field(ge=1)
    dataset_name: str
    dataset_version: str
    experiments: list[BenchmarkExperiment] = Field(min_length=1)
    comparisons: list[ExperimentComparison] = Field(min_length=1)

    model_config = ConfigDict(extra="forbid", frozen=True)

    @model_validator(mode="after")
    def validate_comparison_references(self) -> ExperimentPlan:
        identifiers = [item.experiment_id for item in self.experiments]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("experiment IDs must be unique")
        known = set(identifiers)
        if any(
            item.baseline_experiment not in known or item.candidate_experiment not in known
            for item in self.comparisons
        ):
            raise ValueError("experiment comparisons must reference declared experiment IDs")
        return self


def load_experiment_plan(path: Path | None = None) -> ExperimentPlan:
    plan_path = (
        path if path is not None else Path(__file__).with_name("datasets") / "experiments_v1.json"
    )
    try:
        payload = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not load benchmark plan at {plan_path}") from error
    return ExperimentPlan.model_validate(payload)
