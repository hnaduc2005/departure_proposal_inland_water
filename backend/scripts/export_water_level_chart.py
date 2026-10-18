"""Export a publication-ready five-station water-level time-series chart."""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd


STATIONS = {
    "TanChau": "Tân Châu",
    "ChauDoc": "Châu Đốc",
    "VamNao": "Vàm Nao",
    "MyThuan": "Mỹ Thuận",
    "CanTho": "Cần Thơ",
}

COLORS = {
    "TanChau": "#1f77b4",
    "ChauDoc": "#ff7f0e",
    "VamNao": "#2ca02c",
    "MyThuan": "#d62728",
    "CanTho": "#9467bd",
}


def export_chart(input_path: Path, output_path: Path) -> tuple[pd.Timestamp, pd.Timestamp, int]:
    data = pd.read_csv(
        input_path,
        usecols=["timestamp", "station_name", "water_level"],
        parse_dates=["timestamp"],
    )
    data["water_level"] = pd.to_numeric(data["water_level"], errors="coerce")
    data = data[
        data["station_name"].isin(STATIONS)
        & data["timestamp"].notna()
        & data["water_level"].notna()
    ].copy()

    # The original 15-minute observations are reduced to daily averages so that
    # the long-term variation remains readable across the full eight-year span.
    daily = (
        data.set_index("timestamp")
        .groupby("station_name")["water_level"]
        .resample("D")
        .mean()
        .rename("water_level")
        .reset_index()
    )

    fig, ax = plt.subplots(figsize=(20, 10), dpi=200, layout="constrained")
    for station_key, station_label in STATIONS.items():
        values = daily[daily["station_name"] == station_key]
        ax.plot(
            values["timestamp"],
            values["water_level"],
            label=station_label,
            color=COLORS[station_key],
            linewidth=0.72,
            alpha=0.9,
            rasterized=True,
        )

    start, end = daily["timestamp"].min(), daily["timestamp"].max()
    ax.set_title(
        "Biến động mực nước trung bình ngày tại 5 trạm quan trắc\n"
        f"({start:%d/%m/%Y} – {end:%d/%m/%Y})",
        fontsize=19,
        fontweight="bold",
        pad=18,
    )
    ax.set_xlabel("Thời gian", fontsize=14, labelpad=10)
    ax.set_ylabel("Mực nước (m)", fontsize=14, labelpad=10)
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.xaxis.set_minor_locator(mdates.MonthLocator(bymonth=(4, 7, 10)))
    ax.grid(axis="y", color="#b8c2cc", linewidth=0.7, alpha=0.65)
    ax.grid(axis="x", which="major", color="#d6dce3", linewidth=0.6, alpha=0.55)
    ax.set_axisbelow(True)
    ax.legend(
        title="Trạm quan trắc",
        loc="upper center",
        bbox_to_anchor=(0.5, -0.14),
        ncol=5,
        frameon=False,
        fontsize=12,
        title_fontsize=12,
    )
    ax.tick_params(axis="both", which="major", labelsize=12)
    ax.spines[["top", "right"]].set_visible(False)
    ax.text(
        0,
        -0.215,
        "Nguồn: dữ liệu quan trắc lịch sử; biểu diễn bằng trung bình ngày từ chuỗi 15 phút.",
        transform=ax.transAxes,
        fontsize=10.5,
        color="#4c5968",
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return start, end, len(daily)


def main() -> None:
    workspace = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=workspace / "historical_water_level.csv")
    parser.add_argument(
        "--output",
        type=Path,
        default=workspace / "water-level-5-stations-2018-2026.png",
    )
    args = parser.parse_args()

    start, end, rows = export_chart(args.input, args.output)
    print(f"Exported {args.output.resolve()} ({rows:,} daily station records; {start:%Y-%m-%d} to {end:%Y-%m-%d})")


if __name__ == "__main__":
    main()
