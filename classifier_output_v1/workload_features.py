"""Feature extraction used by the K8sight workload classifier."""
import numpy as np
from collections import Counter

STEP_SECONDS = 15
WINDOW = 8
STRIDE = 1
FEATURE_NAMES = [
    "cpu_cv", "cpu_rel_range", "cpu_rel_slope", "cpu_trend_r2",
    "cpu_half_logratio", "cpu_peak_to_mean", "cpu_skew", "cpu_lag1_autocorr",
    "cpu_diff_std_rel", "cpu_max_abs_diff_rel", "cpu_zero_crossings",
    "cpu_lowfreq_power_frac", "cpu_hf_power_frac", "mem_rel_range",
    "mem_rel_slope", "mem_cpu_corr",
]

def _safe_corr(a, b):
    if np.std(a) < 1e-9 or np.std(b) < 1e-9:
        return 0.0
    c = float(np.corrcoef(a, b)[0, 1])
    return c if np.isfinite(c) else 0.0

def extract_window_features(cpu_mc, mem_mib):
    cpu = np.asarray(cpu_mc, dtype=float)
    mem = np.asarray(mem_mib, dtype=float)
    n = len(cpu)
    if n != WINDOW or len(mem) != WINDOW:
        raise ValueError(f"Expected {WINDOW} samples per window")
    x = np.arange(n, dtype=float)
    mean = float(cpu.mean())
    den = max(abs(mean), 1.0)
    sd = float(cpu.std())
    dev = cpu - mean
    slope, intercept = np.polyfit(x, cpu, 1)
    fit = slope * x + intercept
    ss_tot = float((dev ** 2).sum())
    r2 = 1.0 - float(((cpu - fit) ** 2).sum()) / ss_tot if ss_tot > 1e-12 else 0.0
    half = n // 2
    first = float(cpu[:half].mean())
    second = float(cpu[half:].mean())
    power = np.abs(np.fft.rfft(dev)) ** 2
    total = float(power[1:].sum()) + 1e-12
    low = float(power[1:3].sum()) / total
    high = float(power[3:].sum()) / total
    d = np.diff(cpu)
    signs = np.sign(dev)
    signs = signs[signs != 0]
    crossings = int((np.diff(signs) != 0).sum()) if len(signs) > 1 else 0
    skew = float((dev ** 3).mean() / sd ** 3) if sd > 1e-9 else 0.0
    mden = max(abs(float(mem.mean())), 1.0)
    mslope = float(np.polyfit(x, mem, 1)[0])
    return {
        "cpu_cv": sd / den,
        "cpu_rel_range": float(cpu.max() - cpu.min()) / den,
        "cpu_rel_slope": float(slope) * (n - 1) / den,
        "cpu_trend_r2": float(r2),
        "cpu_half_logratio": float(np.log(second + 1.0) - np.log(first + 1.0)),
        "cpu_peak_to_mean": float(cpu.max()) / den,
        "cpu_skew": skew,
        "cpu_lag1_autocorr": _safe_corr(cpu[:-1], cpu[1:]),
        "cpu_diff_std_rel": float(d.std()) / den,
        "cpu_max_abs_diff_rel": float(np.abs(d).max()) / den,
        "cpu_zero_crossings": crossings,
        "cpu_lowfreq_power_frac": low,
        "cpu_hf_power_frac": high,
        "mem_rel_range": float(mem.max() - mem.min()) / mden,
        "mem_rel_slope": mslope * (n - 1) / mden,
        "mem_cpu_corr": _safe_corr(cpu, mem),
    }

def classify_trace(bundle, cpu_millicores, memory_mib):
    cpu = np.asarray(cpu_millicores, dtype=float)
    mem = np.asarray(memory_mib, dtype=float)
    starts = list(range(0, len(cpu) - WINDOW + 1, STRIDE))
    if not starts:
        raise ValueError(f"Need at least {WINDOW} samples")
    names = bundle["config"]["feature_names"]
    X = np.array([
        [extract_window_features(cpu[s:s+WINDOW], mem[s:s+WINDOW])[f] for f in names]
        for s in starts
    ])
    preds = bundle["model"].predict(X)
    counts = Counter(preds)
    label, votes = counts.most_common(1)[0]
    return {
        "window_predictions": [str(p) for p in preds],
        "majority_label": str(label),
        "majority_share": float(votes / len(preds)),
    }
