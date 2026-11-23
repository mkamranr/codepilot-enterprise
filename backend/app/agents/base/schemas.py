"""Structured input/output contracts of every agent (validated with Pydantic)."""

from typing import Literal

from pydantic import BaseModel, Field

Confidence = Literal["low", "medium", "high"]
Severity = Literal["critical", "high", "medium", "low", "info"]


class ModuleInfo(BaseModel):
    name: str
    path: str = ""
    purpose: str = ""


class RepositoryAnalysis(BaseModel):
    project_type: str = "unknown"
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    package_managers: list[str] = Field(default_factory=list)
    architecture: str = "unknown"
    entry_points: list[str] = Field(default_factory=list)
    modules: list[ModuleInfo] = Field(default_factory=list)
    api_layers: list[str] = Field(default_factory=list)
    database_layers: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    test_frameworks: list[str] = Field(default_factory=list)
    test_locations: list[str] = Field(default_factory=list)
    configuration_files: list[str] = Field(default_factory=list)
    repository_summary: str = ""


class Hypothesis(BaseModel):
    hypothesis: str
    confidence: Confidence = "medium"
    evidence: list[str] = Field(default_factory=list)


class IssueAnalysis(BaseModel):
    problem_statement: str
    expected_behavior: str = ""
    actual_behavior: str = ""
    reproduction_steps: list[str] = Field(default_factory=list)
    affected_components: list[str] = Field(default_factory=list)
    related_files: list[str] = Field(default_factory=list)
    root_cause_hypotheses: list[Hypothesis] = Field(default_factory=list)
    verified_facts: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    investigation_confidence: Confidence = "medium"


class MigrationRequirement(BaseModel):
    required: bool = False
    description: str = ""


class ArchitectureAnalysis(BaseModel):
    architecture_assessment: str
    proposed_solution: str
    impacted_modules: list[str] = Field(default_factory=list)
    files_likely_to_change: list[str] = Field(default_factory=list)
    new_files: list[str] = Field(default_factory=list)
    database_migrations: MigrationRequirement = Field(default_factory=MigrationRequirement)
    api_changes: list[str] = Field(default_factory=list)
    backward_compatibility: list[str] = Field(default_factory=list)
    security_implications: list[str] = Field(default_factory=list)
    performance_implications: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)


class PlanStep(BaseModel):
    step: int
    description: str
    files: list[str] = Field(default_factory=list)
    expected_result: str = ""


class ImplementationPlan(BaseModel):
    summary: str
    steps: list[PlanStep] = Field(..., min_length=1, max_length=40)
    risks: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    test_strategy: str = ""


class SearchReplace(BaseModel):
    search: str = Field(..., min_length=1)
    replace: str


class FileEdit(BaseModel):
    path: str = Field(..., min_length=1, max_length=500)
    action: Literal["create", "modify", "delete"]
    content: str | None = None
    edits: list[SearchReplace] = Field(default_factory=list)
    explanation: str = ""


class CodingOutput(BaseModel):
    summary: str
    changes: list[FileEdit] = Field(default_factory=list, max_length=60)
    notes: list[str] = Field(default_factory=list)


class FailureAnalysis(BaseModel):
    check: str
    cause: str
    suggested_fix: str = ""
    files: list[str] = Field(default_factory=list)


class TestAnalysis(BaseModel):
    __test__ = False
    summary: str
    failures: list[FailureAnalysis] = Field(default_factory=list)
    failure_source: Literal["change", "tests", "environment", "none", "unknown"] = "unknown"
    recommended_next_action: Literal["fix_code", "fix_tests", "environment_issue", "none"] = "fix_code"


class Finding(BaseModel):
    severity: Severity
    category: str
    confirmed: bool = False
    file_path: str | None = None
    line_number: int | None = None
    title: str
    description: str
    evidence: str = ""
    recommendation: str = ""


class ReviewOutput(BaseModel):
    summary: str
    verdict: Literal["approve", "changes_required"]
    findings: list[Finding] = Field(default_factory=list, max_length=100)
