"""Download original research inputs without changing operational data.

Usage: python backend/scripts/collect_interpolation_sources.py --output <folder>
Only public, explicitly selected URLs are downloaded. Files are validated by
signature, hashed, and retained unchanged alongside a source manifest.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import shutil
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


SOURCES = [
    ("hull_bathymetry_2018", "hull_bathymetry_2018.7z", "https://api.library.hull.ac.uk/hydra-contents/hull-17952/1-VMD_Channel_BedLevels_2018%20%28.bin", "7z", "University of Hull", "CC BY-NC-SA 4.0"),
    ("hull_discharge_2001_2018", "hull_discharge_2001_2018.xlsx", "https://api.library.hull.ac.uk/hydra-contents/hull-17953/1-VMD_DischargeRecords_2001_2018%20%28Excel%20file%29.xlsx", "zip", "University of Hull", "CC BY-NC-SA 4.0"),
    ("eidc_discharge_2005_2015", "eidc_discharge_2005_2015.zip", "https://data-package.ceh.ac.uk/data/ac5b28ca-e087-4aec-974a-5a9f84b06595.zip", "zip", "NERC Environmental Information Data Centre", "Open Government Licence; see original catalogue"),
    ("siwrr_discharge_2010_2011", "siwrr_discharge_2010_2011.xls", "https://www.siwrr.org.vn/docs/afd/download/Tai%20lieu%20du%20an%20-%20Project%20Documents/LMDCZ-Q-H%20data/Discharge%285stations%292010-2011.xls", "xls", "SIWRR / LMDCZ", "Reuse terms not verified; contact SIWRR before redistribution"),
    ("siwrr_adcp_report", "siwrr_adcp_survey_report.pdf", "https://www.siwrr.org.vn/docs/afd/download/Ket%20qua%20Du%20an%20-%20Project%20Results/WP1/WP1_Report%20LMDCZ_survey%20campaign_final.pdf", "pdf", "SIWRR / LMDCZ", "Reuse terms not verified; report only"),
    ("southern_waterway_notice_202604", "southern_waterway_notice_202604.pdf", "https://vimawasouth.gov.vn/img_data/files/CCPN-588%20TBL%20thuong%20xuyen%20thang%204_2026.pdf", "pdf", "Southern Maritime and Waterway Branch", "Official notice; retain attribution and publication date"),
    ("hull_water_level_2016_2018", "hull_water_level_2016_2018.xlsx", "https://api.library.hull.ac.uk/hydra-contents/hull-17954/1-VMD_WaterLevelRecords_2016and2018%20%28Excel%20file%29.xlsx", "zip", "University of Hull", "CC BY-NC-SA 4.0; verified in archived metadata"),
    ("siwrr_water_level_2010_2011", "siwrr_water_level_2010_2011.xls", "https://www.siwrr.org.vn/docs/afd/download/Tai%20lieu%20du%20an%20-%20Project%20Documents/LMDCZ-Q-H%20data/WaterLevel%286station%29%202010-2011%29.xls", "xls", "SIWRR / LMDCZ", "Reuse terms not verified; contact SIWRR before redistribution"),
    ("hull_bathymetry_metadata", "hull_bathymetry_metadata.xml", "https://api.library.hull.ac.uk/hydra-contents/hull-17952/solr.xml", "xml", "University of Hull", "Dataset metadata"),
    ("hull_discharge_metadata", "hull_discharge_metadata.xml", "https://api.library.hull.ac.uk/hydra-contents/hull-17953/solr.xml", "xml", "University of Hull", "Dataset metadata"),
    ("hull_water_level_metadata", "hull_water_level_metadata.xml", "https://api.library.hull.ac.uk/hydra-contents/hull-17954/solr.xml", "xml", "University of Hull", "Dataset metadata"),
    ("eidc_catalogue", "eidc_catalogue.html", "https://catalogue.ceh.ac.uk/documents/ac5b28ca-e087-4aec-974a-5a9f84b06595", "html", "NERC Environmental Information Data Centre", "Dataset catalogue"),
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def valid_signature(path: Path, kind: str) -> bool:
    with path.open("rb") as stream:
        magic = stream.read(100).lstrip()
    return {
        "7z": magic.startswith(b"7z\xbc\xaf\x27\x1c"),
        "zip": magic.startswith(b"PK\x03\x04"),
        "xls": magic.startswith(bytes.fromhex("d0cf11e0a1b11ae1")),
        "pdf": magic.startswith(b"%PDF"),
        "xml": magic.startswith(b"<"), "html": magic.startswith(b"<"),
    }[kind]


def download(item: tuple, output: Path) -> dict:
    source_id, filename, url, kind, publisher, license_note = item
    path = output / "raw" / filename
    record = {"source_id": source_id, "file": f"raw/{filename}", "url": url,
              "publisher": publisher, "license_note": license_note}
    try:
        if not path.exists() or not valid_signature(path, kind):
            temporary = path.with_suffix(path.suffix + ".partial")
            for attempt in range(3):
                try:
                    request = urllib.request.Request(url, headers={"User-Agent": "Research dataset collection/1.0"})
                    with urllib.request.urlopen(request, timeout=35) as response, temporary.open("wb") as target:
                        total = 0
                        while chunk := response.read(1024 * 1024):
                            total += len(chunk)
                            if total > 512 * 1024 * 1024:
                                raise ValueError("Download exceeds 512 MB")
                            target.write(chunk)
                    if not valid_signature(temporary, kind):
                        raise ValueError(f"Unexpected file signature for {kind}")
                    temporary.replace(path)
                    break
                except Exception:
                    if attempt == 2:
                        raise
                    time.sleep(attempt + 1)
        record.update(status="downloaded", bytes=path.stat().st_size, sha256=sha256(path),
                      collected_at_utc=datetime.now(timezone.utc).isoformat())
        print(f"OK {source_id}: {path.stat().st_size:,} bytes", flush=True)
    except Exception as exc:
        record.update(status="failed", error=str(exc))
        print(f"FAILED {source_id}: {exc}", flush=True)
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    output = args.output.resolve()
    (output / "raw").mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        records = list(pool.map(lambda item: download(item, output), SOURCES))
    local_sources = [
        ("project_water_levels", "historical_water_level.csv", "project_historical_water_level.csv"),
        ("mrc_river_geometry", "public/map/toa_do_mang_song_cang_tram_nghien_cuu.csv", "mrc_river_geometry.csv"),
    ]
    for source_id, relative, filename in local_sources:
        source = args.project_root / relative
        if source.is_file():
            target = output / "raw" / filename
            if not target.exists() or sha256(source) != sha256(target):
                shutil.copy2(source, target)
            records.append({"source_id": source_id, "file": f"raw/{filename}", "origin": relative,
                            "status": "copied_local", "bytes": target.stat().st_size, "sha256": sha256(target),
                            "license_note": "Retain project provenance; original measurement licence and datum require verification"})
    (output / "download_manifest.json").write_text(json.dumps({"schema_version": 1, "sources": records}, ensure_ascii=False, indent=2), encoding="utf-8")
    failures = [record["source_id"] for record in records if record["status"] == "failed"]
    if failures:
        raise SystemExit(f"Unresolved downloads: {failures}")


if __name__ == "__main__":
    main()
