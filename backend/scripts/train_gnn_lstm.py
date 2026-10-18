"""Train and export the five-station GNN--LSTM model.

The module consumes ``backend/data/processed_gnn_v1_1`` produced by
``build_gnn_dataset.py``.  It deliberately uses only PyTorch primitives: the
river graph is small, so a custom edge-conditioned message-passing layer is
both easier to audit and avoids a PyTorch-Geometric/DGL runtime dependency.

PyTorch is imported lazily.  Consequently, package/metric helpers in this file
remain importable on the API server, where PyTorch is intentionally optional.

Typical usage from the repository root::

    python backend/scripts/train_gnn_lstm.py \
        --dataset-dir backend/data/processed_gnn_v1_1 \
        --output-dir backend/data/trained_models/gnn_lstm_v1_2 \
        --epochs 100 --run-loso

The resulting ZIP is one joint, safe, framework-neutral GNN--LSTM package.  It
contains the shared LSTM encoder, GNN blocks and forecast head in the same
NumPy state dict instead of a pickle/``.pt`` file.  Import this single ZIP as a
``GNN_LSTM`` model; the components are trained end-to-end and must not be split
into separate LSTM and GNN artifacts.  This script never manufactures a
trained model: the ZIP is written only after a real optimization/evaluation
run completes.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
import json
import math
import os
import random
import shutil
import sys
import time
import uuid
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np


ENGINE_NAME = "torch_gnn_lstm_v1"
PACKAGE_SCHEMA_VERSION = "gnn-lstm-model-package-v1.0"
ARCHITECTURE_SCHEMA_VERSION = "edge-conditioned-gnn-lstm-v1.0"
DEFAULT_STATION_ORDER = [
    "TAN_CHAU",
    "CHAU_DOC",
    "VAM_NAO",
    "MY_THUAN",
    "CAN_THO",
]
REQUIRED_GRAPH_FILES = (
    "edge_index.npy",
    "edge_attr.npy",
    "node_features.npy",
)


class TrainingError(RuntimeError):
    """Raised when training cannot safely continue."""


@dataclass(slots=True)
class TrainingConfig:
    """Reproducible experiment configuration.

    ``run_loso`` retrains five independent folds.  This is intentionally not a
    cheap post-hoc mask: the held station is excluded from both historical
    water-level inputs and supervised training loss for the entire fold.
    """

    dataset_dir: str = "backend/data/processed_gnn_v1_1"
    output_dir: str = "backend/data/trained_models/gnn_lstm_v1_2"
    model_name: str = "GNN-LSTM Mekong 5 stations"
    model_version: str = "1.2.0"
    seed: int = 20260825
    batch_size: int = 32
    epochs: int = 80
    patience: int = 12
    learning_rate: float = 5.0e-4
    weight_decay: float = 5.0e-4
    gradient_clip_norm: float = 1.0
    huber_delta: float = 1.0
    temporal_hidden_dim: int = 48
    temporal_layers: int = 1
    static_hidden_dim: int = 16
    graph_hidden_dim: int = 64
    graph_layers: int = 1
    forecast_hidden_dim: int = 32
    dropout: float = 0.30
    input_noise_std: float = 0.02
    covariate_dropout: float = 0.10
    water_history_node_dropout: float = 0.05
    early_stopping_min_delta: float = 1.0e-4
    num_workers: int = 0
    device: str = "auto"
    run_loso: bool = False
    loso_epochs: int | None = None
    max_zip_mb: float = 100.0

    def validate(self) -> None:
        if self.batch_size < 1:
            raise ValueError("batch_size must be >= 1")
        if self.epochs < 1 or self.patience < 1:
            raise ValueError("epochs and patience must be >= 1")
        if self.loso_epochs is not None and self.loso_epochs < 1:
            raise ValueError("loso_epochs must be >= 1 when provided")
        if self.learning_rate <= 0 or self.weight_decay < 0:
            raise ValueError("learning_rate must be > 0 and weight_decay >= 0")
        if self.gradient_clip_norm <= 0 or self.huber_delta <= 0:
            raise ValueError("gradient_clip_norm and huber_delta must be > 0")
        dimensions = (
            self.temporal_hidden_dim,
            self.temporal_layers,
            self.static_hidden_dim,
            self.graph_hidden_dim,
            self.graph_layers,
            self.forecast_hidden_dim,
        )
        if any(value < 1 for value in dimensions):
            raise ValueError("all architecture dimensions/layer counts must be >= 1")
        if not 0.0 <= self.dropout < 1.0:
            raise ValueError("dropout must be in [0, 1)")
        if self.input_noise_std < 0 or self.early_stopping_min_delta < 0:
            raise ValueError("noise std and early-stopping min delta must be >= 0")
        for name, value in (
            ("covariate_dropout", self.covariate_dropout),
            ("water_history_node_dropout", self.water_history_node_dropout),
        ):
            if not 0.0 <= value < 1.0:
                raise ValueError(f"{name} must be in [0, 1)")
        if self.num_workers < 0:
            raise ValueError("num_workers must be >= 0")
        if self.max_zip_mb <= 0 or self.max_zip_mb > 100:
            raise ValueError("max_zip_mb must be in (0, 100] for the backend importer")


def _require_torch():
    """Return PyTorch or raise an actionable error without a global import."""

    try:
        import torch
    except ImportError as exc:  # pragma: no cover - depends on local environment
        raise ImportError(
            "PyTorch is required for training. Use Python 3.10--3.12/Google "
            "Colab and install a current torch 2.x build before running the "
            "training cells. Package/metric helpers do not require PyTorch."
        ) from exc
    return torch


def _load_dataset_class():
    """Load the sibling dataset loader even when this file is notebook-imported."""

    try:
        from gnn_dataset_loader import NumpyGNNSlidingWindowDataset

        return NumpyGNNSlidingWindowDataset
    except ImportError:
        loader_path = Path(__file__).with_name("gnn_dataset_loader.py")
        if not loader_path.exists():
            raise ImportError(f"Cannot find dataset loader: {loader_path}")
        spec = importlib.util.spec_from_file_location("gnn_dataset_loader", loader_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot import dataset loader: {loader_path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules.setdefault("gnn_dataset_loader", module)
        spec.loader.exec_module(module)
        return module.NumpyGNNSlidingWindowDataset


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise TrainingError(f"Missing required file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise TrainingError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise TrainingError(f"Expected a JSON object in {path}")
    return payload


def validate_dataset_contract(dataset_dir: str | Path) -> dict[str, Any]:
    """Validate the preprocessing contract before allocating a model/GPU."""

    root = Path(dataset_dir).expanduser().resolve()
    metadata = _read_json(root / "metadata.json")
    validation = metadata.get("validation", {})
    if validation.get("status") != "OK":
        raise TrainingError(
            "processed_gnn validation.status must be 'OK'; rebuild/validate the "
            "dataset before training"
        )
    leakage = metadata.get("leakage_audit", {})
    if leakage.get("status") != "PASS":
        raise TrainingError(
            f"Dataset leakage audit did not pass: {leakage.get('failed_checks', [])}"
        )

    stations = metadata.get("stations")
    features = metadata.get("features", {})
    sequence = metadata.get("sequence", {})
    if not isinstance(stations, list) or not stations:
        raise TrainingError("metadata.stations must be a non-empty list")
    station_order = [str(item.get("code")) for item in stations]
    if station_order != DEFAULT_STATION_ORDER:
        raise TrainingError(
            f"Unexpected station order {station_order}; expected {DEFAULT_STATION_ORDER}"
        )
    for key in ("dynamic", "static", "edge"):
        if not isinstance(features.get(key), list) or not features[key]:
            raise TrainingError(f"metadata.features.{key} must be a non-empty list")
    target_features = features.get("target")
    if isinstance(target_features, str):
        target_features = [target_features]
    if target_features != ["water_level_m"]:
        raise TrainingError(
            "metadata.features.target must be water_level_m (string or one-item list)"
        )
    if sequence.get("timestep_minutes") != 15:
        raise TrainingError("This model package requires a 15-minute timestep")
    if int(sequence.get("L", 0)) <= 0 or int(sequence.get("H", 0)) <= 0:
        raise TrainingError("metadata.sequence L/H must be positive")

    graph_dir = root / "graph"
    missing_graph = [name for name in REQUIRED_GRAPH_FILES if not (graph_dir / name).is_file()]
    if missing_graph:
        raise TrainingError(f"Missing graph artifacts: {missing_graph}")
    edge_index = np.load(graph_dir / "edge_index.npy", allow_pickle=False)
    edge_attr = np.load(graph_dir / "edge_attr.npy", allow_pickle=False)
    node_features = np.load(graph_dir / "node_features.npy", allow_pickle=False)
    node_count = len(stations)
    if edge_index.ndim != 2 or edge_index.shape[0] != 2:
        raise TrainingError(f"edge_index must be [2,E], got {edge_index.shape}")
    if edge_attr.shape != (edge_index.shape[1], len(features["edge"])):
        raise TrainingError(
            "edge_attr shape disagrees with edge_index/metadata: "
            f"{edge_attr.shape}"
        )
    if node_features.shape != (node_count, len(features["static"])):
        raise TrainingError(
            "node_features shape disagrees with station/static metadata: "
            f"{node_features.shape}"
        )
    if edge_index.size and (edge_index.min() < 0 or edge_index.max() >= node_count):
        raise TrainingError("edge_index contains an out-of-range node index")
    for name, array in (("edge_attr", edge_attr), ("node_features", node_features)):
        if not np.all(np.isfinite(array)):
            raise TrainingError(f"{name} contains NaN/Inf after preprocessing")

    for split in ("train", "validation", "test"):
        split_info = metadata.get("splits", {}).get(split, {})
        if int(split_info.get("sample_count", 0)) < 1:
            raise TrainingError(f"Split {split!r} contains no valid samples")
        split_dir = root / split
        for filename in (
            "X_dynamic_base.npy",
            "Y_base.npy",
            "Y_raw_base.npy",
            "target_mask_base.npy",
            "timestamps_utc_ns.npy",
            "sample_start_idx.npy",
        ):
            if not (split_dir / filename).is_file():
                raise TrainingError(f"Missing {split}/{filename}")

    target_scaler = _read_json(root / "scalers" / "target_scaler.json")
    if float(target_scaler.get("scale", 0.0)) <= 0:
        raise TrainingError("Target scaler scale must be positive")
    return metadata


def set_deterministic_seed(seed: int) -> None:
    """Seed Python, NumPy and PyTorch and request deterministic kernels."""

    random.seed(seed)
    np.random.seed(seed)
    torch = _require_torch()
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    if hasattr(torch.backends, "cudnn"):
        torch.backends.cudnn.benchmark = False
        torch.backends.cudnn.deterministic = True
    try:
        torch.use_deterministic_algorithms(True, warn_only=True)
    except (AttributeError, TypeError):  # pragma: no cover - older torch
        pass


def resolve_device(requested: str = "auto"):
    torch = _require_torch()
    if requested == "auto":
        if torch.cuda.is_available():
            return torch.device("cuda")
        mps = getattr(torch.backends, "mps", None)
        if mps is not None and mps.is_available():
            return torch.device("mps")
        return torch.device("cpu")
    device = torch.device(requested)
    if device.type == "cuda" and not torch.cuda.is_available():
        raise TrainingError("CUDA was requested but is unavailable")
    return device


def _progress_bar(iterable, *, desc: str, unit: str, leave: bool):
    """Return a notebook/terminal tqdm bar, with a dependency-safe fallback."""

    try:
        from tqdm.auto import tqdm
    except ImportError:  # pragma: no cover - requirements include tqdm
        return iterable
    return tqdm(
        iterable,
        desc=desc,
        unit=unit,
        leave=leave,
        dynamic_ncols=True,
    )


def build_model(architecture: Mapping[str, Any]):
    """Construct the auditable shared-LSTM + edge-conditioned GNN.

    Parameters in ``architecture`` are serialized verbatim in
    ``architecture.json`` so a future NumPy/server adapter can reconstruct the
    exact network without unpickling arbitrary Python objects.
    """

    torch = _require_torch()
    nn = torch.nn

    required = (
        "dynamic_feature_count",
        "static_feature_count",
        "edge_feature_count",
        "forecast_horizon_steps",
        "temporal_hidden_dim",
        "temporal_layers",
        "static_hidden_dim",
        "graph_hidden_dim",
        "graph_layers",
        "forecast_hidden_dim",
        "dropout",
        "water_level_feature_index",
        "water_level_observed_mask_index",
    )
    missing = [key for key in required if key not in architecture]
    if missing:
        raise ValueError(f"Missing architecture keys: {missing}")

    class EdgeConditionedMessagePassing(nn.Module):
        def __init__(self, hidden_dim: int, edge_dim: int, dropout: float) -> None:
            super().__init__()
            self.message_linear = nn.Linear(hidden_dim, hidden_dim, bias=False)
            self.edge_gate = nn.Sequential(
                nn.Linear(edge_dim, hidden_dim),
                nn.Sigmoid(),
            )
            self.edge_bias = nn.Linear(edge_dim, hidden_dim, bias=False)
            self.self_linear = nn.Linear(hidden_dim, hidden_dim)
            self.norm = nn.LayerNorm(hidden_dim)
            self.dropout = nn.Dropout(dropout)

        def forward(self, x, edge_index, edge_attr):
            # x: [B,N,D], edge_index: [2,E], edge_attr: [E,F_edge]
            if edge_index.ndim != 2 or edge_index.shape[0] != 2:
                raise ValueError(f"edge_index must be [2,E], got {tuple(edge_index.shape)}")
            source = edge_index[0].long()
            target = edge_index[1].long()
            source_state = x.index_select(1, source)
            gate = self.edge_gate(edge_attr).unsqueeze(0)
            bias = self.edge_bias(edge_attr).unsqueeze(0)
            messages = self.message_linear(source_state) * gate + bias

            aggregate = torch.zeros_like(x)
            aggregate.index_add_(1, target, messages)
            degree = torch.zeros(x.shape[1], dtype=x.dtype, device=x.device)
            degree.index_add_(
                0,
                target,
                torch.ones(target.shape[0], dtype=x.dtype, device=x.device),
            )
            aggregate = aggregate / degree.clamp_min(1.0).view(1, -1, 1)
            update = torch.nn.functional.gelu(self.self_linear(x) + aggregate)
            return self.norm(x + self.dropout(update))

    class SharedTemporalGNN(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            dynamic_dim = int(architecture["dynamic_feature_count"])
            static_dim = int(architecture["static_feature_count"])
            edge_dim = int(architecture["edge_feature_count"])
            temporal_dim = int(architecture["temporal_hidden_dim"])
            static_hidden = int(architecture["static_hidden_dim"])
            graph_hidden = int(architecture["graph_hidden_dim"])
            forecast_hidden = int(architecture["forecast_hidden_dim"])
            dropout = float(architecture["dropout"])

            self.temporal_encoder = nn.LSTM(
                input_size=dynamic_dim,
                hidden_size=temporal_dim,
                num_layers=int(architecture["temporal_layers"]),
                dropout=dropout if int(architecture["temporal_layers"]) > 1 else 0.0,
                batch_first=True,
            )
            self.static_encoder = nn.Sequential(
                nn.Linear(static_dim, static_hidden),
                nn.GELU(),
                nn.LayerNorm(static_hidden),
            )
            # Availability flag lets LOSO nodes be treated distinctly while
            # retaining their rainfall/tide/static forcing.
            self.fusion = nn.Sequential(
                nn.Linear(temporal_dim + static_hidden + 1, graph_hidden),
                nn.GELU(),
                nn.LayerNorm(graph_hidden),
            )
            self.graph_blocks = nn.ModuleList(
                [
                    EdgeConditionedMessagePassing(graph_hidden, edge_dim, dropout)
                    for _ in range(int(architecture["graph_layers"]))
                ]
            )
            self.forecast_head = nn.Sequential(
                nn.Linear(graph_hidden, forecast_hidden),
                nn.GELU(),
                nn.Dropout(dropout),
                nn.Linear(forecast_hidden, int(architecture["forecast_horizon_steps"])),
            )
            self.water_level_feature_index = int(
                architecture["water_level_feature_index"]
            )
            self.water_level_observed_mask_index = int(
                architecture["water_level_observed_mask_index"]
            )
            self.residual_last_water_level = bool(
                architecture.get("residual_last_water_level", True)
            )
            self.architecture_config = dict(architecture)

        def forward(
            self,
            x_dynamic,
            x_static,
            edge_index,
            edge_attr,
            input_node_mask=None,
        ):
            # Input [B,L,N,F] -> one shared LSTM sequence per node.
            if x_dynamic.ndim != 4:
                raise ValueError(
                    f"x_dynamic must be [B,L,N,F], got {tuple(x_dynamic.shape)}"
                )
            batch_size, _, node_count, _ = x_dynamic.shape
            temporal_input = x_dynamic.permute(0, 2, 1, 3).contiguous()
            temporal_input = temporal_input.view(
                batch_size * node_count,
                temporal_input.shape[2],
                temporal_input.shape[3],
            )
            _, (hidden, _) = self.temporal_encoder(temporal_input)
            temporal = hidden[-1].view(batch_size, node_count, -1)

            static = self.static_encoder(x_static)
            static = static.unsqueeze(0).expand(batch_size, -1, -1)
            if input_node_mask is None:
                availability = torch.ones(
                    (batch_size, node_count, 1),
                    dtype=x_dynamic.dtype,
                    device=x_dynamic.device,
                )
            else:
                availability = input_node_mask.to(x_dynamic.dtype).unsqueeze(-1)
            state = self.fusion(torch.cat((temporal, static, availability), dim=-1))
            for block in self.graph_blocks:
                state = block(state, edge_index, edge_attr)

            # Head produces [B,N,H]; public contract is [B,H,N].
            forecast = self.forecast_head(state)
            if self.residual_last_water_level:
                # Select the latest *observed* causal value in each input
                # window.  A missing final timestep must not silently replace a
                # valid earlier level with the standardized fill value 0.
                observed = (
                    x_dynamic[:, :, :, self.water_level_observed_mask_index] > 0.5
                )
                time_index = torch.arange(
                    x_dynamic.shape[1], device=x_dynamic.device, dtype=torch.long
                ).view(1, -1, 1)
                latest_index = torch.where(observed, time_index, -1).amax(dim=1)
                safe_index = latest_index.clamp_min(0).view(batch_size, 1, node_count, 1)
                water_history = x_dynamic[
                    :, :, :, self.water_level_feature_index
                ].unsqueeze(-1)
                last_level = water_history.gather(1, safe_index).squeeze(1)
                last_level = torch.where(
                    (latest_index >= 0).unsqueeze(-1),
                    last_level,
                    torch.zeros_like(last_level),
                )
                forecast = forecast + last_level
            return forecast.permute(0, 2, 1).contiguous()

    return SharedTemporalGNN()


def masked_huber_loss(prediction, target, mask, delta: float = 1.0, node_weights=None):
    """Huber loss over valid targets with optional node-distance weighting."""

    torch = _require_torch()
    valid = mask.bool() & torch.isfinite(prediction) & torch.isfinite(target)
    if not bool(valid.any()):
        return None
    raw_huber = torch.nn.functional.huber_loss(
        prediction, target, delta=float(delta), reduction="none"
    )
    if node_weights is not None:
        # node_weights shape: [N] or [1, 1, N]
        if node_weights.ndim == 1:
            w = node_weights.view(1, 1, -1)
        else:
            w = node_weights
        weighted_huber = raw_huber * w
        return weighted_huber[valid].mean()
    return raw_huber[valid].mean()


def _collate_samples(samples: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Batch time tensors while keeping the invariant graph unreplicated."""

    if not samples:
        raise ValueError("Cannot collate an empty batch")
    torch = _require_torch()

    def stack(name: str, dtype=None):
        array = np.stack([np.asarray(sample[name]) for sample in samples], axis=0)
        tensor = torch.from_numpy(np.ascontiguousarray(array))
        return tensor.to(dtype=dtype) if dtype is not None else tensor

    first = samples[0]
    return {
        "X_dynamic": stack("X_dynamic", torch.float32),
        "X_static": torch.from_numpy(
            np.array(first["X_static"], dtype=np.float32, copy=True)
        ),
        "edge_index": torch.from_numpy(
            np.array(first["edge_index"], dtype=np.int64, copy=True)
        ),
        "edge_attr": torch.from_numpy(
            np.array(first["edge_attr"], dtype=np.float32, copy=True)
        ),
        "Y": stack("Y", torch.float32),
        "Y_raw": stack("Y_raw", torch.float32),
        "mask": stack("mask", torch.bool),
        "eval_mask": stack("eval_mask", torch.bool),
        "input_node_mask": stack("input_node_mask", torch.bool),
        "target_timestamps_utc_ns": stack("target_timestamps_utc_ns", torch.int64),
        "sample_index": torch.as_tensor(
            [int(sample["sample_index"]) for sample in samples], dtype=torch.int64
        ),
    }


def _worker_seed(worker_id: int) -> None:
    del worker_id
    torch = _require_torch()
    seed = torch.initial_seed() % (2**32)
    np.random.seed(seed)
    random.seed(seed)


def make_data_loader(
    dataset,
    *,
    batch_size: int,
    shuffle: bool,
    seed: int,
    num_workers: int,
):
    torch = _require_torch()
    generator = torch.Generator()
    generator.manual_seed(seed)
    return torch.utils.data.DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=shuffle,
        num_workers=num_workers,
        collate_fn=_collate_samples,
        worker_init_fn=_worker_seed if num_workers else None,
        generator=generator,
        pin_memory=torch.cuda.is_available(),
        persistent_workers=bool(num_workers),
        drop_last=False,
    )


def _to_device(batch: Mapping[str, Any], device) -> dict[str, Any]:
    keys = (
        "X_dynamic",
        "X_static",
        "edge_index",
        "edge_attr",
        "Y",
        "Y_raw",
        "mask",
        "eval_mask",
        "input_node_mask",
    )
    return {
        key: batch[key].to(device=device, non_blocking=True)
        for key in keys
    }


def _supervision_mask(batch: Mapping[str, Any]):
    # In a strict LOSO fold input_node_mask is false at the held station.  It
    # must be excluded from the training objective, not merely hidden at input.
    return batch["mask"].bool() & batch["input_node_mask"].bool().unsqueeze(1)


def _augment_training_inputs(
    x_dynamic,
    input_node_mask,
    *,
    architecture: Mapping[str, Any],
    config: TrainingConfig,
):
    """Apply causal, mask-aware regularization to training inputs only.

    Noise is added only to standardized continuous values that are marked
    valid.  Exogenous covariates are dropped per sample/node for the complete
    input window so the LSTM cannot simply memorize a short local pattern.
    Randomly hiding a station's water history teaches the graph to reconstruct
    that node from neighbouring stations and external forcing.  Targets are
    intentionally left untouched.
    """

    torch = _require_torch()
    augmented = x_dynamic.clone()
    augmentation = architecture.get("training_augmentation", {})

    if config.input_noise_std > 0:
        for feature_index, valid_mask_index in augmentation.get("noise_specs", []):
            valid = augmented[..., int(valid_mask_index)] > 0.5
            if int(feature_index) == int(architecture["water_level_feature_index"]):
                valid = valid & input_node_mask.bool().unsqueeze(1)
            noise = torch.randn_like(augmented[..., int(feature_index)])
            augmented[..., int(feature_index)] = torch.where(
                valid,
                augmented[..., int(feature_index)]
                + noise * float(config.input_noise_std),
                augmented[..., int(feature_index)],
            )

    if config.covariate_dropout > 0:
        batch_size, _, node_count, _ = augmented.shape
        for feature_index, valid_mask_index in augmentation.get(
            "covariate_dropout_specs", []
        ):
            dropped_node = torch.rand(
                (batch_size, 1, node_count), device=augmented.device
            ) < float(config.covariate_dropout)
            augmented[..., int(feature_index)] = augmented[
                ..., int(feature_index)
            ].masked_fill(dropped_node, 0.0)
            augmented[..., int(valid_mask_index)] = augmented[
                ..., int(valid_mask_index)
            ].masked_fill(dropped_node, 0.0)

    if config.water_history_node_dropout > 0:
        batch_size, _, node_count, _ = augmented.shape
        dropped_node = (
            torch.rand((batch_size, 1, node_count), device=augmented.device)
            < float(config.water_history_node_dropout)
        ) & input_node_mask.bool().unsqueeze(1)
        water_index = int(architecture["water_level_feature_index"])
        observed_index = int(architecture["water_level_observed_mask_index"])
        augmented[..., water_index] = augmented[..., water_index].masked_fill(
            dropped_node, 0.0
        )
        augmented[..., observed_index] = augmented[..., observed_index].masked_fill(
            dropped_node, 0.0
        )
        source_missing_index = augmentation.get("water_level_source_missing_flag_index")
        if source_missing_index is not None:
            augmented[..., int(source_missing_index)] = augmented[
                ..., int(source_missing_index)
            ].masked_fill(dropped_node, 1.0)

    return augmented


def train_one_epoch(
    model,
    loader,
    optimizer,
    *,
    device,
    huber_delta: float,
    gradient_clip_norm: float,
    config: TrainingConfig,
    progress_desc: str | None = None,
    node_weights=None,
) -> dict[str, float]:
    torch = _require_torch()
    model.train()
    total_weighted_loss = 0.0
    valid_values = 0
    skipped_batches = 0
    batches = (
        _progress_bar(loader, desc=progress_desc, unit="batch", leave=False)
        if progress_desc
        else loader
    )
    for raw_batch in batches:
        batch = _to_device(raw_batch, device)
        optimizer.zero_grad(set_to_none=True)
        x_dynamic = _augment_training_inputs(
            batch["X_dynamic"],
            batch["input_node_mask"],
            architecture=model.architecture_config,
            config=config,
        )
        prediction = model(
            x_dynamic,
            batch["X_static"],
            batch["edge_index"],
            batch["edge_attr"],
            batch["input_node_mask"],
        )
        mask = _supervision_mask(batch)
        loss = masked_huber_loss(prediction, batch["Y"], mask, huber_delta, node_weights=node_weights)
        if loss is None:
            skipped_batches += 1
            continue
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), gradient_clip_norm)
        optimizer.step()
        count = int(mask.sum().item())
        total_weighted_loss += float(loss.detach().cpu()) * count
        valid_values += count
        if hasattr(batches, "set_postfix"):
            batches.set_postfix(
                loss=f"{total_weighted_loss / valid_values:.5f}",
                valid=valid_values,
                refresh=False,
            )
    if valid_values == 0:
        raise TrainingError("No supervised targets were available in this epoch")
    return {
        "loss": total_weighted_loss / valid_values,
        "valid_values": float(valid_values),
        "skipped_batches": float(skipped_batches),
    }


def evaluate_loss(
    model,
    loader,
    *,
    device,
    huber_delta: float,
    use_eval_mask: bool,
    progress_desc: str | None = None,
) -> dict[str, float]:
    torch = _require_torch()
    model.eval()
    total_weighted_loss = 0.0
    valid_values = 0
    squared_error = 0.0
    absolute_error = 0.0
    batches = (
        _progress_bar(loader, desc=progress_desc, unit="batch", leave=False)
        if progress_desc
        else loader
    )
    with torch.no_grad():
        for raw_batch in batches:
            batch = _to_device(raw_batch, device)
            prediction = model(
                batch["X_dynamic"],
                batch["X_static"],
                batch["edge_index"],
                batch["edge_attr"],
                batch["input_node_mask"],
            )
            mask = batch["eval_mask"] if use_eval_mask else _supervision_mask(batch)
            loss = masked_huber_loss(prediction, batch["Y"], mask, huber_delta)
            if loss is None:
                continue
            valid = mask & torch.isfinite(prediction) & torch.isfinite(batch["Y"])
            error = prediction[valid] - batch["Y"][valid]
            count = int(valid.sum().item())
            total_weighted_loss += float(loss.detach().cpu()) * count
            squared_error += float(torch.sum(error * error).detach().cpu())
            absolute_error += float(torch.sum(torch.abs(error)).detach().cpu())
            valid_values += count
            if hasattr(batches, "set_postfix"):
                batches.set_postfix(
                    loss=f"{total_weighted_loss / valid_values:.5f}",
                    valid=valid_values,
                    refresh=False,
                )
    if valid_values == 0:
        raise TrainingError("No valid targets were available during evaluation")
    return {
        "loss": total_weighted_loss / valid_values,
        "rmse_scaled": math.sqrt(squared_error / valid_values),
        "mae_scaled": absolute_error / valid_values,
        "valid_values": float(valid_values),
    }


def fit_model(
    model,
    train_loader,
    validation_loader,
    config: TrainingConfig,
    *,
    device,
    fold_name: str = "all_stations",
    epochs: int | None = None,
    node_weights=None,
) -> tuple[list[dict[str, Any]], int, float]:
    """Fit with early stopping; restore the best validation-loss state."""

    torch = _require_torch()
    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=config.learning_rate,
        weight_decay=config.weight_decay,
    )
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
        optimizer, mode="min", factor=0.5, patience=max(2, config.patience // 3)
    )
    max_epochs = int(epochs or config.epochs)
    history: list[dict[str, Any]] = []
    best_state: dict[str, Any] | None = None
    best_epoch = 0
    best_loss = math.inf
    epochs_without_improvement = 0

    epochs_progress = _progress_bar(
        range(1, max_epochs + 1),
        desc=f"{fold_name} epochs",
        unit="epoch",
        leave=True,
    )
    for epoch in epochs_progress:
        epoch_start = time.perf_counter()
        train_stats = train_one_epoch(
            model,
            train_loader,
            optimizer,
            device=device,
            huber_delta=config.huber_delta,
            gradient_clip_norm=config.gradient_clip_norm,
            progress_desc=f"{fold_name} train {epoch}/{max_epochs}",
            node_weights=node_weights,
            config=config,
        )
        validation_stats = evaluate_loss(
            model,
            validation_loader,
            device=device,
            huber_delta=config.huber_delta,
            # Checkpoint selection must never inspect the held LOSO node.
            # ``eval_mask`` is reserved for final fold reporting.
            use_eval_mask=False,
            progress_desc=f"{fold_name} validation {epoch}/{max_epochs}",
        )
        scheduler.step(validation_stats["loss"])
        learning_rate = float(optimizer.param_groups[0]["lr"])
        row = {
            "fold": fold_name,
            "epoch": epoch,
            "train_loss": train_stats["loss"],
            "validation_loss": validation_stats["loss"],
            "validation_rmse_scaled": validation_stats["rmse_scaled"],
            "validation_mae_scaled": validation_stats["mae_scaled"],
            "learning_rate": learning_rate,
            "train_valid_values": int(train_stats["valid_values"]),
            "validation_valid_values": int(validation_stats["valid_values"]),
            "elapsed_seconds": time.perf_counter() - epoch_start,
        }
        history.append(row)
        if hasattr(epochs_progress, "set_postfix"):
            epochs_progress.set_postfix(
                train=f"{row['train_loss']:.5f}",
                val=f"{row['validation_loss']:.5f}",
                rmse_z=f"{row['validation_rmse_scaled']:.4f}",
                lr=f"{learning_rate:.1e}",
                refresh=True,
            )
        else:
            print(
                f"[{fold_name}] epoch {epoch:03d}/{max_epochs} "
                f"train={row['train_loss']:.6f} val={row['validation_loss']:.6f} "
                f"rmse(z)={row['validation_rmse_scaled']:.5f} lr={learning_rate:.2e}"
            )

        if (
            validation_stats["loss"]
            < best_loss - float(config.early_stopping_min_delta)
        ):
            best_loss = validation_stats["loss"]
            best_epoch = epoch
            best_state = {
                name: value.detach().cpu().clone()
                for name, value in model.state_dict().items()
            }
            epochs_without_improvement = 0
        else:
            epochs_without_improvement += 1
            if epochs_without_improvement >= config.patience:
                message = (
                    f"[{fold_name}] early stopping at epoch {epoch}; "
                    f"best epoch={best_epoch}"
                )
                if hasattr(epochs_progress, "write"):
                    epochs_progress.write(message)
                else:
                    print(message)
                break

    if best_state is None:
        raise TrainingError("Training did not produce a finite validation checkpoint")
    model.load_state_dict(best_state, strict=True)
    return history, best_epoch, float(best_loss)


def _target_scaler(metadata: Mapping[str, Any], loso_station: str | None) -> tuple[float, float]:
    if loso_station is None:
        scaler_path = Path(str(metadata["_dataset_dir"])) / metadata["scalers"]["target"]
        scaler = _read_json(scaler_path)
    else:
        station_by_code = {
            str(item["code"]): str(item["id"]) for item in metadata["stations"]
        }
        station_id = station_by_code.get(loso_station, loso_station)
        scaler = metadata["loso"]["fold_target_scalers"][station_id]
    mean = float(scaler["mean"])
    scale = float(scaler["scale"])
    if not math.isfinite(mean) or not math.isfinite(scale) or scale <= 0:
        raise TrainingError("Invalid target scaler")
    return mean, scale


def build_persistence_forecast(
    x_dynamic: np.ndarray,
    input_node_mask: np.ndarray,
    *,
    water_level_feature_index: int,
    water_level_observed_mask_index: int,
    forecast_steps: int,
    target_mean: float,
    target_scale: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Causal persistence forecast from the latest valid historical level.

    This baseline never reads ``Y``.  Nodes with no valid history (including a
    held LOSO station) receive a false baseline mask instead of a fabricated
    value.
    """

    x_dynamic = np.asarray(x_dynamic, dtype=np.float32)
    input_node_mask = np.asarray(input_node_mask, dtype=bool)
    if x_dynamic.ndim != 4:
        raise ValueError("x_dynamic must be [B,L,N,F]")
    observed = x_dynamic[:, :, :, water_level_observed_mask_index] > 0.5
    positions = np.arange(x_dynamic.shape[1], dtype=np.int64).reshape(1, -1, 1)
    latest = np.where(observed, positions, -1).max(axis=1)
    safe = np.maximum(latest, 0)
    water = x_dynamic[:, :, :, water_level_feature_index]
    last_scaled = np.take_along_axis(water, safe[:, None, :], axis=1)[:, 0, :]
    valid_node = (latest >= 0) & input_node_mask
    last_m = last_scaled * float(target_scale) + float(target_mean)
    forecast = np.repeat(last_m[:, None, :], int(forecast_steps), axis=1).astype(
        np.float32
    )
    forecast_mask = np.repeat(valid_node[:, None, :], int(forecast_steps), axis=1)
    return forecast, forecast_mask


def collect_predictions(
    model,
    loader,
    *,
    device,
    target_mean: float,
    target_scale: float,
    water_level_feature_index: int,
    water_level_observed_mask_index: int,
) -> dict[str, np.ndarray]:
    """Collect inverse-scaled predictions and observed targets in metres."""

    torch = _require_torch()
    model.eval()
    predictions: list[np.ndarray] = []
    targets: list[np.ndarray] = []
    masks: list[np.ndarray] = []
    persistence_predictions: list[np.ndarray] = []
    persistence_masks: list[np.ndarray] = []
    timestamps: list[np.ndarray] = []
    sample_indices: list[np.ndarray] = []
    with torch.no_grad():
        for raw_batch in loader:
            batch = _to_device(raw_batch, device)
            prediction_scaled = model(
                batch["X_dynamic"],
                batch["X_static"],
                batch["edge_index"],
                batch["edge_attr"],
                batch["input_node_mask"],
            )
            prediction_m = prediction_scaled * target_scale + target_mean
            predictions.append(prediction_m.detach().cpu().numpy().astype(np.float32))
            targets.append(raw_batch["Y_raw"].cpu().numpy().astype(np.float32))
            masks.append(raw_batch["eval_mask"].cpu().numpy().astype(bool))
            persistence, persistence_valid = build_persistence_forecast(
                raw_batch["X_dynamic"].cpu().numpy(),
                raw_batch["input_node_mask"].cpu().numpy(),
                water_level_feature_index=water_level_feature_index,
                water_level_observed_mask_index=water_level_observed_mask_index,
                forecast_steps=prediction_m.shape[1],
                target_mean=target_mean,
                target_scale=target_scale,
            )
            persistence_predictions.append(persistence)
            persistence_masks.append(
                persistence_valid & raw_batch["eval_mask"].cpu().numpy().astype(bool)
            )
            timestamps.append(raw_batch["target_timestamps_utc_ns"].cpu().numpy())
            sample_indices.append(raw_batch["sample_index"].cpu().numpy())
    if not predictions:
        raise TrainingError("Prediction loader returned no batches")
    return {
        "prediction_m": np.concatenate(predictions, axis=0),
        "target_m": np.concatenate(targets, axis=0),
        "mask": np.concatenate(masks, axis=0),
        "persistence_prediction_m": np.concatenate(
            persistence_predictions, axis=0
        ),
        "persistence_mask": np.concatenate(persistence_masks, axis=0),
        "target_timestamps_utc_ns": np.concatenate(timestamps, axis=0),
        "sample_index": np.concatenate(sample_indices, axis=0),
    }


def compute_regression_metrics(
    prediction: np.ndarray,
    target: np.ndarray,
    mask: np.ndarray,
) -> dict[str, float | int]:
    """MAE/RMSE/R2/NSE/KGE using only finite, explicitly observed values."""

    prediction = np.asarray(prediction, dtype=np.float64)
    target = np.asarray(target, dtype=np.float64)
    valid = (
        np.asarray(mask, dtype=bool)
        & np.isfinite(prediction)
        & np.isfinite(target)
    )
    count = int(valid.sum())
    if count == 0:
        return {
            "MAE_m": math.nan,
            "RMSE_m": math.nan,
            "R2": math.nan,
            "NSE": math.nan,
            "KGE": math.nan,
            "bias_m": math.nan,
            "n_values": 0,
        }
    observed = target[valid]
    estimated = prediction[valid]
    error = estimated - observed
    mae = float(np.mean(np.abs(error)))
    rmse = float(np.sqrt(np.mean(np.square(error))))
    bias = float(np.mean(error))
    denominator = float(np.sum(np.square(observed - observed.mean())))
    nse = float(1.0 - np.sum(np.square(error)) / denominator) if denominator > 0 else math.nan

    if count > 1 and np.std(observed) > 0 and np.std(estimated) > 0:
        correlation = float(np.corrcoef(observed, estimated)[0, 1])
    else:
        correlation = math.nan
    if observed.mean() != 0 and np.std(observed) > 0 and math.isfinite(correlation):
        alpha = float(np.std(estimated, ddof=0) / np.std(observed, ddof=0))
        beta = float(estimated.mean() / observed.mean())
        kge = float(
            1.0
            - math.sqrt(
                (correlation - 1.0) ** 2 + (alpha - 1.0) ** 2 + (beta - 1.0) ** 2
            )
        )
    else:
        kge = math.nan
    return {
        "MAE_m": mae,
        "RMSE_m": rmse,
        # R2 is the coefficient of determination; for an uncalibrated forecast
        # with observed mean as reference it is algebraically equal to NSE.
        "R2": nse,
        "NSE": nse,
        "KGE": kge,
        "bias_m": bias,
        "n_values": count,
    }


def compute_peak_metrics(
    prediction: np.ndarray,
    target: np.ndarray,
    mask: np.ndarray,
    *,
    timestep_minutes: int,
) -> dict[str, float | int]:
    """Peak magnitude/timing error per forecast window, then average."""

    prediction = np.asarray(prediction, dtype=np.float64)
    target = np.asarray(target, dtype=np.float64)
    mask = np.asarray(mask, dtype=bool)
    if prediction.ndim != 3:
        raise ValueError("Peak metrics require [B,H,N] arrays")
    magnitude_errors: list[float] = []
    timing_errors: list[float] = []
    for batch_index in range(prediction.shape[0]):
        for node_index in range(prediction.shape[2]):
            valid = (
                mask[batch_index, :, node_index]
                & np.isfinite(prediction[batch_index, :, node_index])
                & np.isfinite(target[batch_index, :, node_index])
            )
            positions = np.flatnonzero(valid)
            if positions.size == 0:
                continue
            pred_values = prediction[batch_index, positions, node_index]
            true_values = target[batch_index, positions, node_index]
            pred_peak_local = int(np.argmax(pred_values))
            true_peak_local = int(np.argmax(true_values))
            magnitude_errors.append(
                abs(float(pred_values[pred_peak_local] - true_values[true_peak_local]))
            )
            timing_errors.append(
                abs(float(positions[pred_peak_local] - positions[true_peak_local]))
                * timestep_minutes
            )
    if not magnitude_errors:
        return {
            "peak_magnitude_MAE_m": math.nan,
            "peak_timing_MAE_minutes": math.nan,
            "n_peak_sequences": 0,
        }
    return {
        "peak_magnitude_MAE_m": float(np.mean(magnitude_errors)),
        "peak_timing_MAE_minutes": float(np.mean(timing_errors)),
        "n_peak_sequences": len(magnitude_errors),
    }


def build_test_metric_rows(
    prediction_bundle: Mapping[str, np.ndarray],
    station_order: Sequence[str],
    *,
    split: str = "test",
    method: str = "gnn_lstm",
    timestep_minutes: int = 15,
    fold: str = "all_stations",
) -> list[dict[str, Any]]:
    prediction = prediction_bundle["prediction_m"]
    target = prediction_bundle["target_m"]
    mask = prediction_bundle["mask"]
    rows: list[dict[str, Any]] = []
    selections: list[tuple[str, np.ndarray, np.ndarray, np.ndarray]] = [
        ("ALL", prediction, target, mask)
    ]
    for index, code in enumerate(station_order):
        selections.append(
            (code, prediction[:, :, index : index + 1], target[:, :, index : index + 1], mask[:, :, index : index + 1])
        )
    for station, pred_slice, target_slice, mask_slice in selections:
        row: dict[str, Any] = {
            "method": method,
            "split": split,
            "fold": fold,
            "station": station,
        }
        row.update(compute_regression_metrics(pred_slice, target_slice, mask_slice))
        row.update(
            compute_peak_metrics(
                pred_slice,
                target_slice,
                mask_slice,
                timestep_minutes=timestep_minutes,
            )
        )
        rows.append(row)
    return rows


def build_horizon_metric_rows(
    prediction_bundle: Mapping[str, np.ndarray],
    station_order: Sequence[str],
    *,
    timestep_minutes: int = 15,
    horizons_hours: Sequence[float] = (1.0, 6.0, 12.0, 24.0),
    method: str = "gnn_lstm",
    fold: str = "all_stations",
) -> list[dict[str, Any]]:
    prediction = prediction_bundle["prediction_m"]
    target = prediction_bundle["target_m"]
    mask = prediction_bundle["mask"]
    rows: list[dict[str, Any]] = []
    horizon_steps = prediction.shape[1]
    for hours in horizons_hours:
        step = int(round(hours * 60 / timestep_minutes))
        if step < 1 or step > horizon_steps:
            continue
        horizon_index = step - 1
        for node_index, station in [(-1, "ALL"), *enumerate(station_order)]:
            if node_index == -1:
                pred_slice = prediction[:, horizon_index, :]
                target_slice = target[:, horizon_index, :]
                mask_slice = mask[:, horizon_index, :]
            else:
                pred_slice = prediction[:, horizon_index, node_index]
                target_slice = target[:, horizon_index, node_index]
                mask_slice = mask[:, horizon_index, node_index]
            row: dict[str, Any] = {
                "method": method,
                "fold": fold,
                "horizon_hours": hours,
                "horizon_step": step,
                "station": station,
            }
            row.update(compute_regression_metrics(pred_slice, target_slice, mask_slice))
            rows.append(row)
    return rows


def _architecture_from_metadata(
    metadata: Mapping[str, Any], config: TrainingConfig
) -> dict[str, Any]:
    dynamic_names = list(metadata["features"]["dynamic"])
    indicator_start = dynamic_names.index("water_level_observed_mask")
    continuous_names = dynamic_names[:indicator_start]
    calendar_names = {"hour_sin", "hour_cos", "day_of_year_sin", "day_of_year_cos"}
    noise_specs: list[list[int]] = []
    covariate_dropout_specs: list[list[int]] = []
    for feature_index, name in enumerate(continuous_names):
        if name == "water_level_m":
            valid_mask_name = "water_level_observed_mask"
        elif name in calendar_names:
            continue
        else:
            valid_mask_name = f"{name}_valid_mask"
        if valid_mask_name not in dynamic_names:
            continue
        valid_mask_index = dynamic_names.index(valid_mask_name)
        noise_specs.append([feature_index, valid_mask_index])
        if name != "water_level_m":
            covariate_dropout_specs.append([feature_index, valid_mask_index])

    return {
        "schema_version": ARCHITECTURE_SCHEMA_VERSION,
        "engine": ENGINE_NAME,
        "class_name": "SharedTemporalGNN",
        "model_class": "SharedTemporalGNN",
        "input_window_steps": int(metadata["sequence"]["L"]),
        "forecast_horizon_steps": int(metadata["sequence"]["H"]),
        "timestep_minutes": int(metadata["sequence"]["timestep_minutes"]),
        "num_nodes": len(metadata["stations"]),
        "dynamic_feature_count": len(dynamic_names),
        "static_feature_count": len(metadata["features"]["static"]),
        "edge_feature_count": len(metadata["features"]["edge"]),
        "water_level_feature_index": dynamic_names.index("water_level_m"),
        "water_level_observed_mask_index": dynamic_names.index(
            "water_level_observed_mask"
        ),
        "dynamic_feature_names": dynamic_names,
        "training_augmentation": {
            "noise_specs": noise_specs,
            "covariate_dropout_specs": covariate_dropout_specs,
            "water_level_source_missing_flag_index": (
                dynamic_names.index("water_level_source_missing_flag")
                if "water_level_source_missing_flag" in dynamic_names
                else None
            ),
        },
        "temporal_hidden_dim": config.temporal_hidden_dim,
        "temporal_layers": config.temporal_layers,
        "static_hidden_dim": config.static_hidden_dim,
        "graph_hidden_dim": config.graph_hidden_dim,
        "graph_layers": config.graph_layers,
        "forecast_hidden_dim": config.forecast_hidden_dim,
        "dropout": config.dropout,
        "residual_last_water_level": True,
        "temporal_encoder": "shared_unidirectional_lstm_per_node",
        "message_passing": "edge_gate_and_edge_bias_degree_mean_with_reverse_edges",
        "input_contract": "X_dynamic[B,L,N,F_dynamic], X_static[N,F_static], edge_index[2,E], edge_attr[E,F_edge]",
        "output_contract": "water_level_scaled[B,H,N]",
    }


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def load_model_weights_npz(
    model,
    source: str | Path | bytes,
    architecture: Mapping[str, Any],
    *,
    device: str = "cpu",
):
    """Safely restore exported NPZ weights into a reconstructed model.

    Unlike ``torch.load``, this function never invokes pickle.  Keys, shapes,
    dtype and finiteness must exactly match ``architecture.parameter_shapes``.
    """

    torch = _require_torch()
    declared = architecture.get("parameter_shapes")
    if not isinstance(declared, dict) or not declared:
        raise TrainingError("architecture.parameter_shapes is required to load weights")
    if isinstance(source, bytes):
        stream: Any = io.BytesIO(source)
    else:
        stream = Path(source).expanduser().resolve()
    try:
        with np.load(stream, allow_pickle=False) as archive:
            if set(archive.files) != set(declared):
                raise TrainingError("NPZ weight keys do not match architecture")
            state: dict[str, Any] = {}
            for name, raw_shape in declared.items():
                array = np.asarray(archive[name])
                expected_shape = tuple(int(value) for value in raw_shape)
                if array.dtype != np.float32 or array.shape != expected_shape:
                    raise TrainingError(
                        f"Weight {name} expected float32 {expected_shape}, "
                        f"received {array.dtype} {array.shape}"
                    )
                if not np.all(np.isfinite(array)):
                    raise TrainingError(f"Weight {name} contains NaN/Inf")
                state[name] = torch.from_numpy(np.array(array, copy=True)).to(device)
    except (OSError, ValueError, EOFError) as exc:
        raise TrainingError("Unable to read model_weights.npz") from exc
    model.to(device)
    model.load_state_dict(state, strict=True)
    return model


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(_json_safe(dict(payload)), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fieldnames: list[str] = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(_json_safe(list(rows)))


def _sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_export_with_backend(zip_path: Path) -> dict[str, Any] | None:
    """Run the API's strict artifact inspector when it is present in the repo."""

    validator_path = Path(__file__).resolve().parents[1] / "app" / "gnn_artifact.py"
    if not validator_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(
        "_gnn_artifact_export_validator", validator_path
    )
    if spec is None or spec.loader is None:
        raise TrainingError(f"Cannot load backend GNN validator: {validator_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        inspected = module.inspect_gnn_artifact(zip_path)
    except Exception as exc:
        error_type = getattr(module, "GnnArtifactError", ())
        if error_type and isinstance(exc, error_type):
            raise TrainingError(f"Export failed backend artifact validation: {exc}") from exc
        raise
    if inspected.get("engine") != ENGINE_NAME:
        raise TrainingError("Backend artifact validator returned an unexpected engine")
    return inspected


def _benchmark_manifest(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    by_station: dict[str, Any] = {}
    overall: dict[str, Any] = {}
    keys = (
        "MAE_m",
        "RMSE_m",
        "R2",
        "NSE",
        "KGE",
        "bias_m",
        "n_values",
        "peak_magnitude_MAE_m",
        "peak_timing_MAE_minutes",
    )
    for row in rows:
        if str(row.get("method", "")).casefold() != "gnn_lstm":
            continue
        metrics = {key.lower(): row.get(key) for key in keys}
        if row.get("station") == "ALL":
            overall = metrics
        else:
            by_station[str(row.get("station"))] = metrics
    return {"overall": overall, "stations": by_station}


def export_model_package(
    *,
    model,
    metadata: Mapping[str, Any],
    config: TrainingConfig,
    architecture: Mapping[str, Any],
    training_history: Sequence[Mapping[str, Any]],
    test_metric_rows: Sequence[Mapping[str, Any]],
    horizon_metric_rows: Sequence[Mapping[str, Any]],
    test_predictions: Mapping[str, np.ndarray],
    best_epoch: int,
    best_validation_loss: float,
    loso_metric_rows: Sequence[Mapping[str, Any]] = (),
) -> Path:
    """Export a checksum-protected, importer-compatible ZIP under 100 MB."""

    torch = _require_torch()
    del torch  # state_dict tensors expose the methods used below
    dataset_dir = Path(str(metadata["_dataset_dir"])).resolve()
    output_dir = Path(config.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"gnn_lstm_{config.model_version.replace('.', '_')}.zip"
    final_zip = output_dir / zip_name

    stations = [
        {
            "id": item["id"],
            "code": item["code"],
            "name_vi": item["name_vi"],
            "node_index": int(item["node_index"]),
        }
        for item in metadata["stations"]
    ]
    station_order = [item["code"] for item in stations]
    if station_order != DEFAULT_STATION_ORDER:
        raise TrainingError("Refusing to export a package with a changed station order")

    state_dict = model.state_dict()
    weight_arrays = {
        # The import/runtime contract intentionally has one numeric dtype.  The
        # architecture has no integer buffers (no BatchNorm counters), but the
        # explicit cast also protects the contract from future harmless layers.
        name: tensor.detach().cpu().numpy().astype(np.float32, copy=False)
        for name, tensor in state_dict.items()
    }
    parameter_shapes = {
        name: list(array.shape) for name, array in weight_arrays.items()
    }
    parameter_dtypes = {
        name: str(array.dtype) for name, array in weight_arrays.items()
    }
    architecture_payload = dict(architecture)
    architecture_payload["parameter_shapes"] = parameter_shapes
    architecture_payload["parameter_dtypes"] = parameter_dtypes
    architecture_payload["parameter_count"] = int(
        sum(array.size for array in weight_arrays.values())
    )

    feature_schema = {
        "schema_version": metadata.get("schema_version"),
        "station_order": station_order,
        "dynamic": metadata["features"]["dynamic"],
        "static": metadata["features"]["static"],
        "edge": metadata["features"]["edge"],
        "target": (
            [metadata["features"]["target"]]
            if isinstance(metadata["features"]["target"], str)
            else metadata["features"]["target"]
        ),
        "warnings": metadata["features"].get("warnings", {}),
        "causal_feature_policy": metadata.get("causal_feature_policy", {}),
        "scaler_version": metadata.get("scalers", {}).get("version"),
    }
    # Keep this deliberately minimal: the backend validator treats the exact
    # mapping as part of the runtime tensor contract.  Rich station/reach
    # metadata remains available in dataset_metadata.json.
    station_mapping = {
        code: index for index, code in enumerate(station_order)
    }
    created_at = datetime.now(timezone.utc).isoformat()
    manifest = {
        "schema_version": PACKAGE_SCHEMA_VERSION,
        "engine": ENGINE_NAME,
        "framework": "pytorch",
        "artifact_format": "torch-state-dict-npz-v1",
        "name": config.model_name,
        "version": config.model_version,
        "kind": "SPATIOTEMPORAL",
        "created_at_utc": created_at,
        "input_window_steps": int(metadata["sequence"]["L"]),
        "forecast_horizon_steps": int(metadata["sequence"]["H"]),
        "time_step_minutes": int(metadata["sequence"]["timestep_minutes"]),
        "num_nodes": len(stations),
        "num_edges": int(np.load(dataset_dir / "graph" / "edge_index.npy", allow_pickle=False).shape[1]),
        "dynamic_feature_count": len(metadata["features"]["dynamic"]),
        "static_feature_count": len(metadata["features"]["static"]),
        "edge_feature_count": len(metadata["features"]["edge"]),
        "station_order": station_order,
        "best_epoch": int(best_epoch),
        "best_validation_loss_scaled": float(best_validation_loss),
        "training": {
            "seed": int(config.seed),
            "best_epoch": int(best_epoch),
            "best_validation_loss_scaled": float(best_validation_loss),
            "optimizer": "AdamW",
            "early_stopping_split": "validation",
            "test_used_for_model_selection": False,
        },
        "benchmark_test": _benchmark_manifest(test_metric_rows),
        "loso_evaluated": bool(loso_metric_rows),
        "dataset_schema_version": metadata.get("schema_version"),
        "dataset_version": str(metadata.get("schema_version") or "processed_gnn-v1"),
        "dataset_leakage_audit": metadata.get("leakage_audit", {}).get("status"),
        "checksums_file": "checksums.sha256",
        "runtime_note": (
            "The ZIP contains validated NumPy state-dict weights. Deployment "
            "requires the torch_gnn_lstm_v1 runtime adapter and the same causal "
            "dynamic feature pipeline."
        ),
    }

    # Stage beside the destination.  Do not use tempfile.TemporaryDirectory:
    # on recent Windows/Python builds its 0700 ACL can become inaccessible to
    # sandboxed notebook kernels immediately after creation.
    package = output_dir / f".gnn_lstm_package_{uuid.uuid4().hex}"
    temporary_zip = output_dir / f".{zip_name}.tmp"
    package.mkdir(parents=False, exist_ok=False)
    try:
        _write_json(package / "manifest.json", manifest)
        _write_json(package / "architecture.json", architecture_payload)
        _write_json(package / "feature_schema.json", feature_schema)
        _write_json(package / "station_mapping.json", station_mapping)
        dataset_payload = {key: value for key, value in metadata.items() if key != "_dataset_dir"}
        _write_json(package / "dataset_metadata.json", dataset_payload)
        _write_json(package / "experiment_config.json", asdict(config))
        np.savez_compressed(package / "model_weights.npz", **weight_arrays)

        graph_output = package / "graph"
        graph_output.mkdir()
        for filename in REQUIRED_GRAPH_FILES:
            shutil.copy2(dataset_dir / "graph" / filename, graph_output / filename)
        scaler_output = package / "scalers"
        shutil.copytree(dataset_dir / "scalers", scaler_output)

        _write_csv(package / "training_history.csv", training_history)
        _write_csv(package / "test_metrics.csv", test_metric_rows)
        _write_csv(package / "horizon_metrics.csv", horizon_metric_rows)
        if loso_metric_rows:
            _write_csv(package / "loso_metrics.csv", loso_metric_rows)
        np.savez_compressed(
            package / "test_predictions.npz",
            **{
                key: np.asarray(value)
                for key, value in test_predictions.items()
            },
        )

        readme = (
            "Joint GNN-LSTM Mekong model package\n"
            "======================================\n"
            "Engine: torch_gnn_lstm_v1\n"
            "Registry kind: SPATIOTEMPORAL (API import kind: GNN_LSTM).\n"
            "This single ZIP contains the jointly trained shared LSTM encoder, "
            "GNN blocks and forecast head; do not import the parts separately.\n"
            "Input: 72 h (288 x 15 min), five river-station nodes.\n"
            "Output: 24 h (96 x 15 min) water level in standardized units; "
            "target scaler converts to metres.\n"
            "HydroRIVERS discharge is a modelled prior, not observed discharge.\n"
            "Copernicus DEM is surface elevation, not river depth.\n"
            "Loading model_weights.npz never requires pickle.\n"
        )
        (package / "README.txt").write_text(readme, encoding="utf-8")

        members = sorted(
            path for path in package.rglob("*") if path.is_file() and path.name != "checksums.sha256"
        )
        checksum_lines = [
            f"{_sha256_file(path)}  {path.relative_to(package).as_posix()}"
            for path in members
        ]
        (package / "checksums.sha256").write_text(
            "\n".join(checksum_lines) + "\n", encoding="utf-8"
        )

        if temporary_zip.exists():
            temporary_zip.unlink()
        with zipfile.ZipFile(
            temporary_zip,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
            allowZip64=False,
        ) as archive:
            for path in sorted(item for item in package.rglob("*") if item.is_file()):
                archive.write(path, path.relative_to(package).as_posix())
        size_mb = temporary_zip.stat().st_size / (1024 * 1024)
        if size_mb > config.max_zip_mb:
            temporary_zip.unlink(missing_ok=True)
            raise TrainingError(
                f"Exported ZIP is {size_mb:.2f} MB, above limit {config.max_zip_mb:.2f} MB"
            )
        try:
            _validate_export_with_backend(temporary_zip)
        except Exception:
            temporary_zip.unlink(missing_ok=True)
            raise
        os.replace(temporary_zip, final_zip)
    finally:
        # The target is generated above and must remain an immediate child of
        # output_dir before any recursive cleanup is attempted.
        resolved_package = package.resolve()
        if (
            resolved_package.parent == output_dir
            and resolved_package.name.startswith(".gnn_lstm_package_")
        ):
            shutil.rmtree(resolved_package, ignore_errors=True)
        resolved_temporary_zip = temporary_zip.resolve()
        if (
            resolved_temporary_zip.parent == output_dir
            and resolved_temporary_zip.name == f".{zip_name}.tmp"
            and resolved_temporary_zip.exists()
        ):
            resolved_temporary_zip.unlink(missing_ok=True)

    print(f"Exported importer package: {final_zip} ({final_zip.stat().st_size / 1024**2:.2f} MB)")
    return final_zip


def run_training(config: TrainingConfig) -> dict[str, Any]:
    """Train the deployable model, optionally run five strict LOSO folds, export ZIP."""

    config.validate()
    dataset_dir = Path(config.dataset_dir).expanduser().resolve()
    metadata = validate_dataset_contract(dataset_dir)
    # Private runtime-only key is stripped before dataset_metadata.json export.
    metadata["_dataset_dir"] = str(dataset_dir)
    set_deterministic_seed(config.seed)
    device = resolve_device(config.device)
    torch = _require_torch()
    if device.type == "cuda":
        properties = torch.cuda.get_device_properties(device)
        print(
            "Training device: "
            f"{device} ({properties.name}, {properties.total_memory / 1024**3:.1f} GiB, "
            f"PyTorch CUDA {torch.version.cuda})"
        )
    else:
        print(f"Training device: {device}")

    Dataset = _load_dataset_class()
    datasets = {
        split: Dataset(dataset_dir, split, as_torch=False)
        for split in ("train", "validation", "test")
    }
    loaders = {
        split: make_data_loader(
            dataset,
            batch_size=config.batch_size,
            shuffle=(split == "train"),
            seed=config.seed,
            num_workers=config.num_workers,
        )
        for split, dataset in datasets.items()
    }
    architecture = _architecture_from_metadata(metadata, config)
    model = build_model(architecture).to(device)
    history, best_epoch, best_validation_loss = fit_model(
        model,
        loaders["train"],
        loaders["validation"],
        config,
        device=device,
    )
    target_mean, target_scale = _target_scaler(metadata, None)
    test_predictions = collect_predictions(
        model,
        loaders["test"],
        device=device,
        target_mean=target_mean,
        target_scale=target_scale,
        water_level_feature_index=int(architecture["water_level_feature_index"]),
        water_level_observed_mask_index=int(
            architecture["water_level_observed_mask_index"]
        ),
    )
    station_order = [str(item["code"]) for item in metadata["stations"]]
    test_rows = build_test_metric_rows(
        test_predictions,
        station_order,
        timestep_minutes=int(metadata["sequence"]["timestep_minutes"]),
    )
    horizon_rows = build_horizon_metric_rows(
        test_predictions,
        station_order,
        timestep_minutes=int(metadata["sequence"]["timestep_minutes"]),
    )
    persistence_bundle = {
        "prediction_m": test_predictions["persistence_prediction_m"],
        "target_m": test_predictions["target_m"],
        "mask": test_predictions["persistence_mask"],
    }
    test_rows.extend(
        build_test_metric_rows(
            persistence_bundle,
            station_order,
            timestep_minutes=int(metadata["sequence"]["timestep_minutes"]),
            method="persistence",
        )
    )
    horizon_rows.extend(
        build_horizon_metric_rows(
            persistence_bundle,
            station_order,
            timestep_minutes=int(metadata["sequence"]["timestep_minutes"]),
            method="persistence",
        )
    )

    all_history = list(history)
    loso_rows: list[dict[str, Any]] = []
    if config.run_loso:
        for fold_index, station_code in enumerate(station_order):
            fold_seed = config.seed + fold_index + 1
            set_deterministic_seed(fold_seed)
            fold_datasets = {
                split: Dataset(
                    dataset_dir,
                    split,
                    loso_station=station_code,
                    as_torch=False,
                )
                for split in ("train", "validation", "test")
            }
            fold_loaders = {
                split: make_data_loader(
                    dataset,
                    batch_size=config.batch_size,
                    shuffle=(split == "train"),
                    seed=fold_seed,
                    num_workers=config.num_workers,
                )
                for split, dataset in fold_datasets.items()
            }
            fold_model = build_model(architecture).to(device)
            fold_history, fold_best_epoch, _ = fit_model(
                fold_model,
                fold_loaders["train"],
                fold_loaders["validation"],
                config,
                device=device,
                fold_name=f"LOSO_{station_code}",
                epochs=config.loso_epochs or config.epochs,
            )
            all_history.extend(fold_history)
            fold_mean, fold_scale = _target_scaler(metadata, station_code)
            fold_predictions = collect_predictions(
                fold_model,
                fold_loaders["test"],
                device=device,
                target_mean=fold_mean,
                target_scale=fold_scale,
                water_level_feature_index=int(
                    architecture["water_level_feature_index"]
                ),
                water_level_observed_mask_index=int(
                    architecture["water_level_observed_mask_index"]
                ),
            )
            rows = build_test_metric_rows(
                fold_predictions,
                station_order,
                timestep_minutes=int(metadata["sequence"]["timestep_minutes"]),
                method="gnn_lstm_loso",
                fold=station_code,
            )
            # eval_mask contains only the held station, so keep the held row and
            # annotate the fold checkpoint selected without test peeking.
            held_row = next(row for row in rows if row["station"] == station_code)
            held_row["best_epoch"] = fold_best_epoch
            loso_rows.append(held_row)
            del fold_model, fold_datasets, fold_loaders
            if str(device).startswith("cuda"):
                _require_torch().cuda.empty_cache()

    package_path = export_model_package(
        model=model,
        metadata=metadata,
        config=config,
        architecture=architecture,
        training_history=all_history,
        test_metric_rows=test_rows,
        horizon_metric_rows=horizon_rows,
        test_predictions=test_predictions,
        best_epoch=best_epoch,
        best_validation_loss=best_validation_loss,
        loso_metric_rows=loso_rows,
    )
    return {
        "package_path": str(package_path),
        "best_epoch": best_epoch,
        "best_validation_loss_scaled": best_validation_loss,
        "test_metrics": test_rows,
        "horizon_metrics": horizon_rows,
        "loso_metrics": loso_rows,
        "architecture": architecture,
    }


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    defaults = TrainingConfig()
    parser = argparse.ArgumentParser(
        description="Train GNN-LSTM on processed_gnn and export importer ZIP"
    )
    parser.add_argument("--dataset-dir", default=defaults.dataset_dir)
    parser.add_argument("--output-dir", default=defaults.output_dir)
    parser.add_argument("--model-name", default=defaults.model_name)
    parser.add_argument("--model-version", default=defaults.model_version)
    parser.add_argument("--seed", type=int, default=defaults.seed)
    parser.add_argument("--batch-size", type=int, default=defaults.batch_size)
    parser.add_argument("--epochs", type=int, default=defaults.epochs)
    parser.add_argument("--patience", type=int, default=defaults.patience)
    parser.add_argument("--learning-rate", type=float, default=defaults.learning_rate)
    parser.add_argument("--weight-decay", type=float, default=defaults.weight_decay)
    parser.add_argument(
        "--temporal-hidden-dim", type=int, default=defaults.temporal_hidden_dim
    )
    parser.add_argument("--graph-hidden-dim", type=int, default=defaults.graph_hidden_dim)
    parser.add_argument(
        "--forecast-hidden-dim", type=int, default=defaults.forecast_hidden_dim
    )
    parser.add_argument("--dropout", type=float, default=defaults.dropout)
    parser.add_argument(
        "--input-noise-std", type=float, default=defaults.input_noise_std
    )
    parser.add_argument(
        "--covariate-dropout", type=float, default=defaults.covariate_dropout
    )
    parser.add_argument(
        "--water-history-node-dropout",
        type=float,
        default=defaults.water_history_node_dropout,
    )
    parser.add_argument(
        "--early-stopping-min-delta",
        type=float,
        default=defaults.early_stopping_min_delta,
    )
    parser.add_argument("--num-workers", type=int, default=defaults.num_workers)
    parser.add_argument("--device", default=defaults.device)
    parser.add_argument("--run-loso", action="store_true")
    parser.add_argument("--loso-epochs", type=int)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    config = TrainingConfig(
        dataset_dir=args.dataset_dir,
        output_dir=args.output_dir,
        model_name=args.model_name,
        model_version=args.model_version,
        seed=args.seed,
        batch_size=args.batch_size,
        epochs=args.epochs,
        patience=args.patience,
        learning_rate=args.learning_rate,
        weight_decay=args.weight_decay,
        temporal_hidden_dim=args.temporal_hidden_dim,
        graph_hidden_dim=args.graph_hidden_dim,
        forecast_hidden_dim=args.forecast_hidden_dim,
        dropout=args.dropout,
        input_noise_std=args.input_noise_std,
        covariate_dropout=args.covariate_dropout,
        water_history_node_dropout=args.water_history_node_dropout,
        early_stopping_min_delta=args.early_stopping_min_delta,
        num_workers=args.num_workers,
        device=args.device,
        run_loso=args.run_loso,
        loso_epochs=args.loso_epochs,
    )
    result = run_training(config)
    overall = next(
        row for row in result["test_metrics"] if row.get("station") == "ALL"
    )
    print(
        "Test overall: "
        f"MAE={overall['MAE_m']:.4f} m, RMSE={overall['RMSE_m']:.4f} m, "
        f"NSE={overall['NSE']:.4f}"
    )
    print(f"ZIP ready for import: {result['package_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
