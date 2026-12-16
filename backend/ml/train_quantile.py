import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, root_mean_squared_error
from sklearn.model_selection import train_test_split

ARTIFACT_DIR = Path(__file__).resolve().parent / "artifacts"
MODEL_PATH = ARTIFACT_DIR / "eta_quantile_bundle.joblib"
METRICS_PATH = ARTIFACT_DIR / "metrics.json"

FEATURE_COLUMNS = [
    "current_delay_min",
    "segment_dist_km",
    "scheduled_seg_min",
    "buffer_slack_min",
    "priority_rank",
    "is_major_junction",
    "lead_train_delay_min",
    "headway_gap_min",
    "is_fog_or_peak_window",
]


def generate_corridor_training_data(n_samples: int = 3000, seed: int = 42) -> pd.DataFrame:
    """
    Simulates realistic Indian Railways coaching train segment runs across
    trunk corridors (varying priority ranks, buffer slack, headway gaps, and fog windows).
    """
    rng = np.random.default_rng(seed)

    current_delay = rng.choice(
        [0, 5, 12, 20, 35, 50, 75, 110],
        size=n_samples,
        p=[0.25, 0.15, 0.15, 0.15, 0.12, 0.08, 0.06, 0.04],
    ).astype(float)
    current_delay += rng.normal(0, 3, size=n_samples)
    current_delay = np.clip(current_delay, 0, 240)

    segment_dist_km = rng.integers(95, 465, size=n_samples).astype(float)
    scheduled_seg_min = (segment_dist_km / rng.uniform(68, 92, size=n_samples)) * 60.0
    buffer_slack_min = rng.integers(5, 22, size=n_samples).astype(float)
    priority_rank = rng.choice([1, 2, 3], size=n_samples, p=[0.35, 0.40, 0.25]).astype(float)
    is_major_junction = rng.choice([0, 1], size=n_samples, p=[0.3, 0.7]).astype(float)

    # Preceding train state on the same block (999 = clear block ahead)
    has_lead_train = rng.choice([0, 1], size=n_samples, p=[0.45, 0.55])
    lead_train_delay_min = np.where(has_lead_train == 1, rng.uniform(0, 95, size=n_samples), 0.0)
    headway_gap_min = np.where(has_lead_train == 1, rng.uniform(8, 85, size=n_samples), 999.0)
    is_fog_or_peak_window = rng.choice([0, 1], size=n_samples, p=[0.70, 0.30]).astype(float)

    # Domain physics for ground-truth next-station arrival delay
    recovery_efficiency = np.where(priority_rank == 1, 0.82, np.where(priority_rank == 2, 0.58, 0.35))
    slack_recovered = np.minimum(current_delay, buffer_slack_min * recovery_efficiency)

    # Headway ripple when a delayed train is ahead within 75 minutes
    active_congestion = (headway_gap_min < 75) & (lead_train_delay_min > 10)
    congestion_penalty = np.where(
        active_congestion,
        np.maximum(0.0, (lead_train_delay_min - 0.35 * headway_gap_min)) * (0.25 + 0.18 * priority_rank),
        0.0,
    )

    # Major junction platform re-sequencing penalty if arriving off-slot
    junction_penalty = np.where(
        (is_major_junction == 1) & (current_delay > 15),
        2.5 + 3.0 * priority_rank,
        0.0,
    )

    # Fog / peak speed restriction drag proportional to distance
    weather_drag = np.where(is_fog_or_peak_window == 1, (segment_dist_km / 100.0) * rng.uniform(2.5, 6.5, size=n_samples), 0.0)

    # Asymmetric right-skewed operational noise (trains lose time faster than they gain it)
    noise = rng.normal(0.5, 3.2, size=n_samples) + rng.exponential(1.8, size=n_samples) * (priority_rank / 2.0)

    actual_next_delay = np.maximum(
        0.0,
        current_delay - slack_recovered + congestion_penalty + junction_penalty + weather_drag + noise,
    )

    df = pd.DataFrame(
        {
            "current_delay_min": np.round(current_delay, 2),
            "segment_dist_km": np.round(segment_dist_km, 1),
            "scheduled_seg_min": np.round(scheduled_seg_min, 1),
            "buffer_slack_min": buffer_slack_min,
            "priority_rank": priority_rank,
            "is_major_junction": is_major_junction,
            "lead_train_delay_min": np.round(lead_train_delay_min, 2),
            "headway_gap_min": np.round(headway_gap_min, 1),
            "is_fog_or_peak_window": is_fog_or_peak_window,
            "actual_next_delay_min": np.round(actual_next_delay, 2),
        }
    )
    return df


def train_and_evaluate():
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    df = generate_corridor_training_data(n_samples=3000)

    X = df[FEATURE_COLUMNS]
    y = df["actual_next_delay_min"]

    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.20, random_state=42)

    models: dict[str, GradientBoostingRegressor] = {}
    for label, alpha in [("p10", 0.10), ("p50", 0.50), ("p90", 0.90)]:
        reg = GradientBoostingRegressor(
            loss="quantile",
            alpha=alpha,
            n_estimators=180,
            max_depth=4,
            learning_rate=0.06,
            subsample=0.85,
            random_state=42,
        )
        reg.fit(X_train, y_train)
        models[label] = reg

    # Evaluate on held-out test set
    naive_pred = X_test["current_delay_min"].to_numpy()
    p10_pred = np.maximum(0.0, models["p10"].predict(X_test))
    p50_pred = np.maximum(0.0, models["p50"].predict(X_test))
    p90_pred = np.maximum(0.0, models["p90"].predict(X_test))

    # Prevent quantile crossing
    p10_pred = np.minimum(p10_pred, p50_pred)
    p90_pred = np.maximum(p90_pred, p50_pred)

    baseline_mae = float(mean_absolute_error(y_test, naive_pred))
    baseline_rmse = float(root_mean_squared_error(y_test, naive_pred))
    ml_mae = float(mean_absolute_error(y_test, p50_pred))
    ml_rmse = float(root_mean_squared_error(y_test, p50_pred))
    mae_improvement_pct = round(((baseline_mae - ml_mae) / baseline_mae) * 100.0, 2)

    in_band = (y_test.to_numpy() >= p10_pred) & (y_test.to_numpy() <= p90_pred)
    interval_coverage_pct = round(float(np.mean(in_band) * 100.0), 2)

    importances = {
        feat: round(float(imp), 4)
        for feat, imp in sorted(
            zip(FEATURE_COLUMNS, models["p50"].feature_importances_),
            key=lambda x: x[1],
            reverse=True,
        )
    }

    metrics = {
        "test_samples": int(len(y_test)),
        "baseline_mae_min": round(baseline_mae, 2),
        "baseline_rmse_min": round(baseline_rmse, 2),
        "ml_p50_mae_min": round(ml_mae, 2),
        "ml_p50_rmse_min": round(ml_rmse, 2),
        "mae_improvement_pct": mae_improvement_pct,
        "interval_coverage_pct": interval_coverage_pct,
        "feature_importances": importances,
    }

    bundle = {
        "models": models,
        "feature_columns": FEATURE_COLUMNS,
        "metrics": metrics,
    }
    joblib.dump(bundle, MODEL_PATH)

    with open(METRICS_PATH, "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)

    print("Saved quantile model bundle to:", MODEL_PATH)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    train_and_evaluate()