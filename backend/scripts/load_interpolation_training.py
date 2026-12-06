"""Small, framework-independent loader; source observations are never imputed."""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np


def load_dataset(path: Path) -> dict:
    with np.load(path, allow_pickle=False) as archive:
        return {key: archive[key].copy() for key in archive.files}


def get_batch(dataset: dict, split="train", count=32) -> tuple[np.ndarray, np.ndarray]:
    starts = dataset[f"{split}_window_start"][:count]
    history, horizon = int(dataset["input_steps"]), int(dataset["output_steps"])
    input_indexes = starts[:, None] + np.arange(history)
    target_indexes = starts[:, None] + history + np.arange(horizon)
    if not dataset["observed"][input_indexes].all() or not dataset["observed"][target_indexes].all():
        raise ValueError("Selected window contains missing source measurements")
    mean, scale = dataset["train_mean"], dataset["train_scale"]
    x = (dataset["levels_m"][input_indexes] - mean) / scale
    y = (dataset["levels_m"][target_indexes] - mean) / scale
    return x.astype(np.float32), y.astype(np.float32)


def linear_chainage_baseline(anchor_predictions_m: np.ndarray, fractions: np.ndarray, *, common_datum_verified=False):
    """Reference inference from endpoint predictions; never observed training labels."""
    if not common_datum_verified:
        raise ValueError("Verify the common vertical datum and apply documented station offsets before spatial interpolation")
    predictions = np.asarray(anchor_predictions_m)
    fractions = np.asarray(fractions)
    if predictions.shape[-1] != 2 or not np.isfinite(predictions).all():
        raise ValueError("Expected finite [..., CHAU_DOC/CAN_THO] endpoint predictions")
    if not np.isfinite(fractions).all() or (fractions < 0).any() or (fractions > 1).any():
        raise ValueError("Fractions must be between the two endpoints")
    return predictions[..., 0, None] * (1 - fractions) + predictions[..., 1, None] * fractions


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--split", choices=["train", "validation", "test"], default="train")
    args = parser.parse_args()
    data = load_dataset(args.bundle / "training/lstm2_water_15min.npz")
    x, y = get_batch(data, args.split)
    print({"station_order": data["station_codes"].tolist(), "X": x.shape, "y": y.shape,
           "windows": len(data[f"{args.split}_window_start"]), "finite": bool(np.isfinite(x).all() and np.isfinite(y).all())})
