# GNN supplemental datasets

This directory contains non-water-level covariates collected for the five-station
Mekong Delta GNN/LSTM study. Raw downloads are kept under `raw/`; clipped and
model-ready derivatives are written under `processed/`.

The accompanying `sources.json` and research report record provenance, access
dates, licenses, spatial/temporal coverage, and the intended GNN feature role.

Start with:

- `REPORT_VI.md`: recommendations, limitations, and GNN-LSTM integration.
- `sources.json`: machine-readable provenance and download/API links.
- `processed/`: model-ready NPZ, clipped GeoTIFF/GeoJSON/Shapefile derivatives.
- `inventory.json`: byte sizes and SHA-256 hashes.

Rebuild and validate with `backend/scripts/collect_gnn_supplemental.py` from the
project root. The collector deliberately keeps long tide gaps and sensor codes;
it does not silently interpolate unavailable observations.
