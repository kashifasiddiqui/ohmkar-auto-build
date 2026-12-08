"""Strict range, step-change, and data-quality validation utilities."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np


@dataclass
class ValidationReport:
    """Validation summary for a single sensor series."""

    column_name: str
    count: int
    lower_bound: float
    upper_bound: float
    observed_min: Optional[float]
    observed_max: Optional[float]
    observed_mean: Optional[float]
    observed_std: Optional[float]
    max_step_change: Optional[float]
    allowed_max_change: Optional[float]
    out_of_bounds_count: int
    step_violations_count: int
    boundary_hits_count: int
    constant_sequence: bool
    passed: bool
    messages: List[str] = field(default_factory=list)


def validate_sensor_series(
    column_name: str,
    values: Sequence[float],
    lower_bound: float,
    upper_bound: float,
    max_change: Optional[float] = None,
) -> ValidationReport:
    """Validate strict bounds, max step changes, and natural fluctuation quality."""
    n = len(values)
    messages: List[str] = []

    if n == 0:
        return ValidationReport(
            column_name=column_name,
            count=0,
            lower_bound=lower_bound,
            upper_bound=upper_bound,
            observed_min=None,
            observed_max=None,
            observed_mean=None,
            observed_std=None,
            max_step_change=None,
            allowed_max_change=max_change,
            out_of_bounds_count=0,
            step_violations_count=0,
            boundary_hits_count=0,
            constant_sequence=False,
            passed=True,
            messages=["No values generated."],
        )

    arr = np.asarray(values, dtype=float)
    obs_min = float(np.min(arr))
    obs_max = float(np.max(arr))
    obs_mean = float(np.mean(arr))
    obs_std = float(np.std(arr))

    tol = 1e-9
    out_of_bounds = int(np.sum((arr < lower_bound - tol) | (arr > upper_bound + tol)))

    diffs = np.abs(np.diff(arr)) if n > 1 else np.array([], dtype=float)
    max_step = float(np.max(diffs)) if diffs.size > 0 else 0.0
    step_violations = (
        int(np.sum(diffs > max_change + tol))
        if max_change is not None and diffs.size > 0
        else 0
    )

    boundary_hits = int(
        np.sum(np.isclose(arr, lower_bound, atol=1e-6) | np.isclose(arr, upper_bound, atol=1e-6))
    )
    constant_sequence = n > 5 and np.allclose(arr, arr[0], atol=1e-9)

    if out_of_bounds > 0:
        messages.append(
            f"{out_of_bounds} value(s) outside strict range [{lower_bound}, {upper_bound}]."
        )
    if step_violations > 0:
        messages.append(
            f"{step_violations} transition(s) exceeded max change {max_change}."
        )
    if constant_sequence:
        messages.append("Generated sequence is artificially constant.")
    if n >= 20 and boundary_hits / n > 0.25:
        messages.append(
            f"High boundary contact rate ({boundary_hits}/{n}); consider lowering noise ratio."
        )

    passed = out_of_bounds == 0 and step_violations == 0 and not constant_sequence
    if passed and not messages:
        messages.append("All strict range and smoothness checks passed.")

    return ValidationReport(
        column_name=column_name,
        count=n,
        lower_bound=lower_bound,
        upper_bound=upper_bound,
        observed_min=round(obs_min, 6),
        observed_max=round(obs_max, 6),
        observed_mean=round(obs_mean, 4),
        observed_std=round(obs_std, 4),
        max_step_change=round(max_step, 6),
        allowed_max_change=max_change,
        out_of_bounds_count=out_of_bounds,
        step_violations_count=step_violations,
        boundary_hits_count=boundary_hits,
        constant_sequence=constant_sequence,
        passed=passed,
        messages=messages,
    )


def summarize_validation_reports(reports: Dict[str, ValidationReport]) -> Dict[str, object]:
    """Aggregate sensor validation reports into a single structured summary."""
    all_passed = all(r.passed for r in reports.values())
    return {
        "all_passed": all_passed,
        "sensor_count": len(reports),
        "sensors": {
            name: {
                "passed": r.passed,
                "count": r.count,
                "lower_bound": r.lower_bound,
                "upper_bound": r.upper_bound,
                "observed_min": r.observed_min,
                "observed_max": r.observed_max,
                "observed_mean": r.observed_mean,
                "observed_std": r.observed_std,
                "max_step_change": r.max_step_change,
                "allowed_max_change": r.allowed_max_change,
                "out_of_bounds_count": r.out_of_bounds_count,
                "step_violations_count": r.step_violations_count,
                "boundary_hits_count": r.boundary_hits_count,
                "messages": r.messages,
            }
            for name, r in reports.items()
        },
    }
