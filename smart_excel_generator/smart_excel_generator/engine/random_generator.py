"""Core bounded mean-reverting stochastic generator with reflection."""

from __future__ import annotations

import math
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from typing import List, Optional, Sequence, Tuple

import numpy as np

from config.settings import SMOOTHNESS_PRESETS


def _quantize_bound(value: float, decimals: int, rounding_mode: str) -> float:
    """Quantize a bound inward so rounded values remain strictly inside [lower, upper]."""
    q = Decimal(10) ** (-decimals) if decimals > 0 else Decimal(1)
    dec = Decimal(str(value))
    return float(dec.quantize(q, rounding=rounding_mode))


def _round_decimal(value: float, decimals: int) -> float:
    """Deterministic decimal rounding without binary float representation artifacts."""
    q = Decimal(10) ** (-decimals) if decimals > 0 else Decimal(1)
    dec = Decimal(str(value))
    return float(dec.quantize(q, rounding=ROUND_HALF_UP))


def compute_valid_rounded_bounds(lower: float, upper: float, decimals: int) -> Tuple[float, float]:
    """Return the tightest representable rounded bounds inside [lower, upper]."""
    if decimals < 0 or decimals > 10:
        raise ValueError("Decimals must be between 0 and 10.")
    min_valid = _quantize_bound(lower, decimals, ROUND_CEILING)
    max_valid = _quantize_bound(upper, decimals, ROUND_FLOOR)
    if min_valid > max_valid:
        raise ValueError(
            f"No value with {decimals} decimal places exists inside [{lower}, {upper}]."
        )
    return min_valid, max_valid


def reflect_within_bounds(candidate: float, lower: float, upper: float) -> float:
    """Reflect candidate values across [lower, upper] to avoid flat boundary clipping."""
    width = upper - lower
    if width <= 0:
        return lower
    position = (candidate - lower) % (2.0 * width)
    if position <= width:
        return lower + position
    return upper - (position - width)


def generate_smooth_series(
    target: float,
    variation: float,
    count: int,
    smoothness: str = "natural",
    initial_value: Optional[float] = None,
    max_change: Optional[float] = None,
    seed: Optional[int] = None,
    decimals: int = 2,
    alpha: Optional[float] = None,
    noise_ratio: Optional[float] = None,
    target_series: Optional[Sequence[float]] = None,
    dt_ratios: Optional[Sequence[float]] = None,
    external_z: Optional[Sequence[float]] = None,
    correlation: float = 0.0,
) -> Tuple[List[float], List[float]]:
    """
    Generate smooth, naturally fluctuating values strictly inside target +/- variation.

    Returns a tuple of (values, standard_normal_innovations) so downstream correlated
    sensors can share standardized environmental innovations.
    """
    if variation <= 0:
        raise ValueError("Variation must be positive.")
    if count < 0:
        raise ValueError("Count cannot be negative.")
    if smoothness not in SMOOTHNESS_PRESETS:
        raise ValueError(f"Invalid smoothness setting: {smoothness}")
    if not -0.99 <= correlation <= 0.99:
        raise ValueError("Correlation must be between -0.99 and 0.99.")
    if max_change is not None and max_change <= 0:
        raise ValueError("Maximum change must be positive.")

    lower = float(target) - float(variation)
    upper = float(target) + float(variation)
    width = upper - lower

    min_valid, max_valid = compute_valid_rounded_bounds(lower, upper, decimals)

    if count == 0:
        return [], []

    if target_series is not None and len(target_series) != count:
        raise ValueError("target_series length must match count.")
    if dt_ratios is not None and len(dt_ratios) != count:
        raise ValueError("dt_ratios length must match count.")
    if external_z is not None and len(external_z) != count:
        raise ValueError("external_z length must match count.")

    preset = SMOOTHNESS_PRESETS[smoothness]
    base_alpha = float(alpha if alpha is not None else preset["alpha"])
    base_noise_ratio = float(noise_ratio if noise_ratio is not None else preset["noise_ratio"])

    if not 0.0 < base_alpha < 1.0:
        raise ValueError("Mean reversion alpha must be strictly between 0 and 1.")
    if base_noise_ratio <= 0.0:
        raise ValueError("Noise ratio must be positive.")

    base_sigma = width * base_noise_ratio

    if initial_value is None:
        current = float(target_series[0]) if target_series is not None else float(target)
    else:
        current = float(initial_value)

    if not lower <= current <= upper:
        raise ValueError("Initial value is outside permitted range.")

    rng = np.random.default_rng(seed)
    z_ind = rng.normal(0.0, 1.0, size=count)

    values: List[float] = []
    innovations: List[float] = []
    prev_rounded: Optional[float] = _round_decimal(current, decimals) if initial_value is not None else None

    for idx in range(count):
        step_target = float(target_series[idx]) if target_series is not None else float(target)
        step_target = min(max(step_target, lower), upper)

        dt_ratio = float(dt_ratios[idx]) if dt_ratios is not None else 1.0
        dt_ratio = max(dt_ratio, 0.05)

        if math.isclose(dt_ratio, 1.0, rel_tol=1e-9):
            eff_alpha = base_alpha
            eff_sigma = base_sigma
        else:
            # Ornstein-Uhlenbeck time scaling preserves long-run variance across irregular gaps
            decay = (1.0 - base_alpha) ** dt_ratio
            eff_alpha = 1.0 - decay
            denom = 1.0 - (1.0 - base_alpha) ** 2
            scale = math.sqrt(max(1.0 - decay * decay, 1e-12) / denom)
            eff_sigma = base_sigma * scale

        if external_z is not None and not math.isclose(correlation, 0.0, abs_tol=1e-12):
            z_step = correlation * float(external_z[idx]) + math.sqrt(1.0 - correlation * correlation) * float(z_ind[idx])
        else:
            z_step = float(z_ind[idx])

        innovations.append(z_step)

        pull = eff_alpha * (step_target - current)
        noise = eff_sigma * z_step
        candidate = current + pull + noise

        if max_change is not None:
            eff_max_change = float(max_change)
            difference = float(np.clip(candidate - current, -eff_max_change, eff_max_change))
            candidate = current + difference

        current = reflect_within_bounds(candidate, lower, upper)
        rounded = _round_decimal(current, decimals)

        # Guarantee rounding never crosses strict limits
        if rounded < min_valid:
            rounded = min_valid
        elif rounded > max_valid:
            rounded = max_valid

        # Guarantee rounding never causes a step larger than max_change
        if max_change is not None and prev_rounded is not None:
            step_delta = rounded - prev_rounded
            if abs(step_delta) > max_change + 1e-12:
                clamped = prev_rounded + math.copysign(max_change, step_delta)
                rounded = _round_decimal(clamped, decimals)
                if rounded < min_valid:
                    rounded = min_valid
                elif rounded > max_valid:
                    rounded = max_valid
                if abs(rounded - prev_rounded) > max_change + 1e-12:
                    # Step inward by one decimal tick toward prev_rounded if needed
                    tick = 10.0 ** (-decimals) if decimals > 0 else 1.0
                    if rounded > prev_rounded:
                        rounded = _round_decimal(rounded - tick, decimals)
                    else:
                        rounded = _round_decimal(rounded + tick, decimals)
                    rounded = min(max(rounded, min_valid), max_valid)

        current = rounded
        prev_rounded = rounded
        values.append(rounded)

    return values, innovations


def generate_smooth_values(
    target: float,
    variation: float,
    count: int,
    smoothness: str = "natural",
    initial_value: Optional[float] = None,
    max_change: Optional[float] = None,
    seed: Optional[int] = None,
    decimals: int = 2,
) -> List[float]:
    """Convenience wrapper matching the baseline signature and returning values only."""
    values, _ = generate_smooth_series(
        target=target,
        variation=variation,
        count=count,
        smoothness=smoothness,
        initial_value=initial_value,
        max_change=max_change,
        seed=seed,
        decimals=decimals,
    )
    return values
