"""Fetch exact MRC Highcharts responses; authentication is environment-only.

MRC_DATA_PORTAL_CHART_KEY must be set by the caller. The key is never written
to a manifest, a URL, a log, or a source file.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import urllib.parse
import urllib.request

STATIONS = {
    "CHAU_DOC": "b9ac7c5068b54fa6b5ad5b59383467a6",
    "CAN_THO": "5c74b82aeece4e8194f06dc61199b9a5",
}


def fetch_station(station: str, chart_id: str, output: Path, start: str, end: str, key: str) -> dict:
    query = urllib.parse.urlencode({"sd": start, "ed": end})
    url = f"https://timeseries.api.mrcmekong.org/api/v1/ts/highcharts/{chart_id}?{query}"
    request = urllib.request.Request(url, headers={
        "accept": "application/json", "Origin": "https://portal.mrcmekong.org",
        "Referer": "https://portal.mrcmekong.org/", "x-mrc-data-portal-chart-key": key,
        "User-Agent": "Mekong research dataset downloader/1.0",
    })
    temporary = output / f"{station.lower()}.json.partial"
    with urllib.request.urlopen(request, timeout=55) as response, temporary.open("wb") as target:
        total = 0
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > 300 * 1024 * 1024:
                raise ValueError(f"Response too large for {station}")
            target.write(chunk)
        server_date = response.headers.get("Date")
        content_type = response.headers.get("Content-Type")
    payload_bytes = temporary.read_bytes()
    if key.encode() in payload_bytes:
        temporary.unlink()
        raise ValueError("Authentication key was unexpectedly present in response; refused to export")
    payload = json.loads(payload_bytes)
    path = output / f"{station.lower()}.json"
    temporary.replace(path)
    summary = {"station_code": station, "chart_id": chart_id, "file": path.name,
        "url": url, "requested_start_utc": start, "requested_end_utc": end,
        "http_status": 200, "response_server_date": server_date, "content_type": content_type,
        "bytes": len(payload_bytes), "sha256": hashlib.sha256(payload_bytes).hexdigest()}
    if isinstance(payload, dict):
        summary["response_keys"] = list(payload)
        summary["series"] = [{"index": i, "name": series.get("name"), "type": series.get("type"),
                              "points": len(series.get("data", [])),
                              "first_points": series.get("data", [])[:2],
                              "last_points": series.get("data", [])[-2:]}
                             for i, series in enumerate(payload.get("series", []))]
        summary["chart_title"] = payload.get("chartTitle")
        summary["yAxis"] = payload.get("yAxis")
    print(json.dumps(summary, ensure_ascii=True), flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start", default="2018-04-25T00:00:00.000Z")
    parser.add_argument("--end", default="2026-11-20T00:00:00.000Z")
    args = parser.parse_args()
    key = os.environ.get("MRC_DATA_PORTAL_CHART_KEY")
    if not key:
        raise SystemExit("Missing MRC_DATA_PORTAL_CHART_KEY environment variable")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(fetch_station, station, chart_id, output, args.start, args.end, key)
                   for station, chart_id in STATIONS.items()]
        sources = [future.result() for future in futures]
    (output / "request_manifest.json").write_text(json.dumps({"sources": sources}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
