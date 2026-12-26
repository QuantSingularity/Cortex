"""Drift statistics: two sample Kolmogorov-Smirnov and Population Stability Index."""

import os
from typing import List, Sequence

import numpy as np
from scipy import stats

# Deliberately stricter than 0.05: every feature is tested repeatedly.
KS_P_VALUE_THRESHOLD = float(os.getenv("KS_THRESHOLD", "0.01"))
PSI_LOW_THRESHOLD = 0.10
PSI_HIGH_THRESHOLD = float(os.getenv("PSI_THRESHOLD", "0.20"))

N_BINS = 10
MIN_SAMPLES = 10
# Floor for empty bins so the logarithm stays finite without dominating the score.
EPS = 1e-4


def ks_test(
    reference: Sequence[float],
    current: Sequence[float],
    threshold: float = KS_P_VALUE_THRESHOLD,
) -> dict:
    if len(reference) < MIN_SAMPLES or len(current) < MIN_SAMPLES:
        raise ValueError(f"At least {MIN_SAMPLES} samples are required")
    statistic, p_value = stats.ks_2samp(reference, current)
    return {
        "statistic": round(float(statistic), 6),
        "p_value": float(p_value),
        "drift_detected": bool(p_value < threshold),
        "threshold": threshold,
    }


def build_bin_edges(reference: Sequence[float], n_bins: int = N_BINS) -> List[float]:
    """Edges covering the whole real line, so no value is ever dropped."""
    values = np.asarray(reference, dtype=float)
    unique = np.unique(values)

    if unique.size <= n_bins:
        # Categorical or binary: one bin per value plus one on each side.
        inner = [
            np.nextafter(unique[0], -np.inf),
            *((unique[:-1] + unique[1:]) / 2),
            np.nextafter(unique[-1], np.inf),
        ]
    else:
        inner = []
        for edge in np.unique(np.quantile(values, np.linspace(0, 1, n_bins + 1))):
            inner.append(edge)
            # Give a heavily repeated value, such as zero, a bin of its own.
            if np.mean(values == edge) >= 1 / n_bins:
                inner.append(np.nextafter(edge, np.inf))

    return [-np.inf, *(float(e) for e in np.unique(inner)), np.inf]


def compute_psi(
    reference: Sequence[float],
    current: Sequence[float],
    n_bins: int = N_BINS,
    threshold: float = PSI_HIGH_THRESHOLD,
) -> dict:
    """PSI = sum((actual% - expected%) * ln(actual% / expected%))."""
    if len(reference) < MIN_SAMPLES or len(current) < MIN_SAMPLES:
        raise ValueError(f"At least {MIN_SAMPLES} samples are required")

    edges = build_bin_edges(reference, n_bins)
    ref_counts, _ = np.histogram(reference, bins=edges)
    cur_counts, _ = np.histogram(current, bins=edges)
    ref_pct = np.clip(ref_counts / ref_counts.sum(), EPS, None)
    cur_pct = np.clip(cur_counts / cur_counts.sum(), EPS, None)
    psi = float(np.sum((cur_pct - ref_pct) * np.log(cur_pct / ref_pct)))

    severity = "none"
    if psi >= PSI_HIGH_THRESHOLD:
        severity = "high"
    elif psi >= PSI_LOW_THRESHOLD:
        severity = "moderate"

    return {
        "psi_score": round(psi, 6),
        "statistic": round(psi, 6),
        "drift_detected": psi >= threshold,
        "threshold": threshold,
        "severity": severity,
    }


def run_full_drift_check(
    reference: Sequence[float],
    current: Sequence[float],
    ks_threshold: float = KS_P_VALUE_THRESHOLD,
    psi_threshold: float = PSI_HIGH_THRESHOLD,
) -> dict:
    ks = ks_test(reference, current, threshold=ks_threshold)
    psi = compute_psi(reference, current, threshold=psi_threshold)
    return {
        "ks": ks,
        "psi": psi,
        "drift_detected": ks["drift_detected"] or psi["drift_detected"],
        "sample_size": len(current),
    }
