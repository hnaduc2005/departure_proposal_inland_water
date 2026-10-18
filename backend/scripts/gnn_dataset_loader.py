"""Lazy loader for the NumPy GNN–LSTM dataset produced by build_gnn_dataset.py.

The dataset stores one time-aligned tensor per split and a list of valid window
starts.  A window is sliced only when ``__getitem__`` is called, so the 72-hour
input is not duplicated thousands of times on disk.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np


class NumpyGNNSlidingWindowDataset:
    """Memory-mapped, framework-neutral sliding-window dataset.

    Parameters
    ----------
    root:
        Directory containing ``metadata.json``, ``graph/`` and split folders.
    split:
        One of ``train``, ``validation`` or ``test``.
    loso_station:
        Optional station code/name/id.  Only its historical water-level
        channels are hidden; rainfall, tide and static spatial attributes stay
        available.  Its observed target remains available through ``eval_mask``.
    as_torch:
        Convert returned arrays to PyTorch tensors.  PyTorch is optional.
    """

    def __init__(
        self,
        root: str | Path,
        split: str,
        *,
        loso_station: str | None = None,
        as_torch: bool = False,
    ) -> None:
        self.root = Path(root).resolve()
        self.split = split
        self.as_torch = as_torch
        if split not in {"train", "validation", "test"}:
            raise ValueError("split must be train, validation, or test")

        with (self.root / "metadata.json").open("r", encoding="utf-8") as f:
            self.metadata = json.load(f)

        split_dir = self.root / split
        required = [
            "X_dynamic_base.npy",
            "Y_base.npy",
            "Y_raw_base.npy",
            "target_mask_base.npy",
            "timestamps_utc_ns.npy",
            "sample_start_idx.npy",
        ]
        missing = [name for name in required if not (split_dir / name).exists()]
        if missing:
            raise FileNotFoundError(f"Missing files in {split_dir}: {missing}")

        self.x_dynamic = np.load(split_dir / "X_dynamic_base.npy", mmap_mode="r")
        self.y = np.load(split_dir / "Y_base.npy", mmap_mode="r")
        self.y_raw = np.load(split_dir / "Y_raw_base.npy", mmap_mode="r")
        self.target_mask = np.load(split_dir / "target_mask_base.npy", mmap_mode="r")
        self.timestamps_ns = np.load(split_dir / "timestamps_utc_ns.npy", mmap_mode="r")
        self.starts = np.load(split_dir / "sample_start_idx.npy", mmap_mode="r")

        graph_dir = self.root / "graph"
        self.x_static = np.load(graph_dir / "node_features.npy", mmap_mode="r")
        self.x_static_raw = np.load(graph_dir / "node_features_raw.npy", mmap_mode="r")
        self.edge_index = np.load(graph_dir / "edge_index.npy", mmap_mode="r")
        self.edge_attr = np.load(graph_dir / "edge_attr.npy", mmap_mode="r")
        self.edge_attr_raw = np.load(graph_dir / "edge_attr_raw.npy", mmap_mode="r")

        sequence = self.metadata["sequence"]
        self.input_steps = int(sequence["L"])
        self.forecast_steps = int(sequence["H"])
        self.dynamic_names = self.metadata["features"]["dynamic"]
        self.station_ids = [item["id"] for item in self.metadata["stations"]]
        self.station_codes = [item["code"] for item in self.metadata["stations"]]
        self.station_names = [item["name_vi"] for item in self.metadata["stations"]]
        self._hide_feature_indices = [
            self.dynamic_names.index(name)
            for name in self.metadata["loso"]["hidden_dynamic_features"]
        ]
        self._water_feature_index = self.dynamic_names.index("water_level_m")
        self._water_observed_mask_index = self.dynamic_names.index(
            "water_level_observed_mask"
        )
        self.loso_station_index = self._resolve_station(loso_station)

        expected_nodes = len(self.station_ids)
        if self.x_dynamic.ndim != 3 or self.x_dynamic.shape[1] != expected_nodes:
            raise ValueError(
                f"X_dynamic_base must be [T, N, F] with N={expected_nodes}; "
                f"got {self.x_dynamic.shape}"
            )
        if self.edge_index.shape[0] != 2:
            raise ValueError(f"edge_index must have shape [2, E], got {self.edge_index.shape}")

    def _resolve_station(self, value: str | None) -> int | None:
        if value is None:
            return None
        key = value.strip().casefold().replace(" ", "_")
        candidates: list[str] = []
        for station_id, code, name in zip(
            self.station_ids, self.station_codes, self.station_names, strict=True
        ):
            candidates.append(station_id.casefold())
            candidates.append(code.casefold())
            candidates.append(name.casefold().replace(" ", "_"))
        for idx in range(len(self.station_ids)):
            if key in candidates[idx * 3 : idx * 3 + 3]:
                return idx
        raise KeyError(
            f"Unknown LOSO station {value!r}; use one of "
            f"{self.station_ids + self.station_codes + self.station_names}"
        )

    def __len__(self) -> int:
        return int(self.starts.shape[0])

    def __getitem__(self, index: int) -> dict[str, Any]:
        if index < 0:
            index += len(self)
        if index < 0 or index >= len(self):
            raise IndexError(index)

        start = int(self.starts[index])
        target_start = start + self.input_steps
        target_end = target_start + self.forecast_steps

        # Copy only one sample so LOSO masking never mutates the memory map.
        x_dynamic = np.array(
            self.x_dynamic[start:target_start], dtype=np.float32, copy=True
        )
        y = np.array(self.y[target_start:target_end], dtype=np.float32, copy=True)
        y_raw = np.array(
            self.y_raw[target_start:target_end], dtype=np.float32, copy=True
        )
        mask = np.array(
            self.target_mask[target_start:target_end], dtype=bool, copy=True
        )
        input_node_mask = np.ones(len(self.station_ids), dtype=bool)

        if self.loso_station_index is not None:
            held = self.loso_station_index
            # Strict LOSO scaling: rebuild the water-level channel and target from
            # raw metres using a TRAIN scaler fitted on the other four stations.
            # No statistic from the held station is needed for this transform.
            fold = self.metadata["loso"]["fold_target_scalers"][
                self.station_ids[held]
            ]
            raw_input = np.asarray(self.y_raw[start:target_start], dtype=np.float32)
            observed_input = (
                x_dynamic[:, :, self._water_observed_mask_index] > 0.5
            )
            x_dynamic[:, :, self._water_feature_index] = 0.0
            x_dynamic[:, :, self._water_feature_index][observed_input] = (
                (raw_input[observed_input] - float(fold["mean"]))
                / float(fold["scale"])
            )
            y.fill(0.0)
            y[mask] = (y_raw[mask] - float(fold["mean"])) / float(fold["scale"])
            x_dynamic[:, held, self._hide_feature_indices] = 0.0
            input_node_mask[held] = False
            eval_mask = np.zeros_like(mask)
            eval_mask[:, held] = mask[:, held]
        else:
            eval_mask = mask.copy()

        sample: dict[str, Any] = {
            "X_dynamic": x_dynamic,                         # [L, N, F_dynamic]
            "X_static": np.asarray(self.x_static),          # [N, F_static]
            "edge_index": np.asarray(self.edge_index),      # [2, E]
            "edge_attr": np.asarray(self.edge_attr),        # [E, F_edge]
            "Y": y,                                         # [H, N]
            "Y_raw": y_raw,                                 # [H, N], metres
            "mask": mask,                                   # [H, N]
            "eval_mask": eval_mask,                         # [H, N]
            "input_node_mask": input_node_mask,             # [N]
            "input_timestamps_utc_ns": np.array(
                self.timestamps_ns[start:target_start], copy=True
            ),
            "target_timestamps_utc_ns": np.array(
                self.timestamps_ns[target_start:target_end], copy=True
            ),
            "sample_index": np.int64(index),
            "start_index": np.int64(start),
        }
        return self._to_torch(sample) if self.as_torch else sample

    @staticmethod
    def _to_torch(sample: dict[str, Any]) -> dict[str, Any]:
        try:
            import torch
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise ImportError(
                "PyTorch is not installed. Install the backend ML requirements "
                "or construct the dataset with as_torch=False."
            ) from exc

        converted: dict[str, Any] = {}
        for key, value in sample.items():
            if isinstance(value, np.ndarray):
                # ``asarray`` may be read-only when backed by mmap.  PyTorch
                # warns about that, so make a small copy for graph/static data.
                arr = value if value.flags.writeable else np.array(value, copy=True)
                converted[key] = torch.from_numpy(arr)
            elif isinstance(value, np.generic):
                converted[key] = value.item()
            else:
                converted[key] = value
        return converted


def as_pyg_data(sample: dict[str, Any]):
    """Wrap one sample in ``torch_geometric.data.Data`` when PyG is installed."""

    try:
        import torch
        from torch_geometric.data import Data
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise ImportError("PyTorch Geometric is optional and is not installed.") from exc

    def tensor(value: Any):
        return value if isinstance(value, torch.Tensor) else torch.as_tensor(value)

    return Data(
        x=tensor(sample["X_static"]).float(),
        edge_index=tensor(sample["edge_index"]).long(),
        edge_attr=tensor(sample["edge_attr"]).float(),
        x_dynamic=tensor(sample["X_dynamic"]).float(),
        y=tensor(sample["Y"]).float(),
        y_raw=tensor(sample["Y_raw"]).float(),
        y_mask=tensor(sample["mask"]).bool(),
        eval_mask=tensor(sample["eval_mask"]).bool(),
        input_node_mask=tensor(sample["input_node_mask"]).bool(),
    )


def as_dgl_graph(sample: dict[str, Any]):
    """Create a DGL graph plus temporal tensors when DGL is installed."""

    try:
        import dgl
        import torch
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise ImportError("DGL and PyTorch are optional and are not installed.") from exc

    edge_index = torch.as_tensor(sample["edge_index"], dtype=torch.int64)
    graph = dgl.graph((edge_index[0], edge_index[1]))
    graph.ndata["static"] = torch.as_tensor(sample["X_static"], dtype=torch.float32)
    graph.edata["features"] = torch.as_tensor(sample["edge_attr"], dtype=torch.float32)
    temporal = {
        "X_dynamic": torch.as_tensor(sample["X_dynamic"], dtype=torch.float32),
        "Y": torch.as_tensor(sample["Y"], dtype=torch.float32),
        "Y_raw": torch.as_tensor(sample["Y_raw"], dtype=torch.float32),
        "mask": torch.as_tensor(sample["mask"], dtype=torch.bool),
        "eval_mask": torch.as_tensor(sample["eval_mask"], dtype=torch.bool),
    }
    return graph, temporal
