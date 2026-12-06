"""Register a validated hybrid package without deleting or overwriting models."""
import argparse
import hashlib
import json
from pathlib import Path

import requests

from backend.app.config import MODEL_DIR
from backend.app.lstm2_route_runtime import ENGINE_NAME, inspect_hybrid_artifact


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", default="outputs/lstm2_tidal_route_v1.zip")
    parser.add_argument("--api", default="http://127.0.0.1:8000/api")
    parser.add_argument("--activate", action="store_true")
    args = parser.parse_args()
    body = Path(args.artifact).read_bytes()
    manifest = inspect_hybrid_artifact(body)[0]
    output = Path("outputs/lstm2_route_deployment_20261120")
    output.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.trust_env = False
    response = session.get(args.api+"/models", timeout=30)
    response.raise_for_status()
    before = response.json()
    if not (output/"registry_before.json").exists():
        (output/"registry_before.json").write_text(json.dumps(before, ensure_ascii=False, indent=2), encoding="utf-8")
    hashes = {file.name: hashlib.sha256(file.read_bytes()).hexdigest() for file in MODEL_DIR.glob("*.zip")}
    if not (output/"artifact_hashes_before.json").exists():
        (output/"artifact_hashes_before.json").write_text(json.dumps(hashes, indent=2), encoding="utf-8")
    existing = next((m for m in before if m["engine"] == ENGINE_NAME
                     and (MODEL_DIR/f"{m['id']}.zip").is_file()
                     and hashlib.sha256((MODEL_DIR/f"{m['id']}.zip").read_bytes()).hexdigest()
                     == hashlib.sha256(body).hexdigest()), None)
    if existing:
        registered = existing
    else:
        response = session.post(args.api+"/models/import", params={"name": "LSTM 2 trạm + nội suy triều",
            "kind": "HYBRID", "version": manifest["version"]}, data=body,
            headers={"Content-Type": "application/zip"}, timeout=45)
        response.raise_for_status()
        registered = response.json()
    if args.activate:
        response = session.post(args.api+f"/models/{registered['id']}/activate", timeout=45)
        response.raise_for_status()
        registered = response.json()
    (output/"registered_model.json").write_text(json.dumps(registered, ensure_ascii=False, indent=2), encoding="utf-8")
    assert all((MODEL_DIR/name).exists() and hashlib.sha256((MODEL_DIR/name).read_bytes()).hexdigest() == value
               for name, value in hashes.items()), "Existing model files changed"
    print(json.dumps({"registered_id": registered["id"], "engine": registered["engine"],
                      "active": registered["active"], "old_artifacts_preserved": len(hashes)}))


if __name__ == "__main__":
    main()
