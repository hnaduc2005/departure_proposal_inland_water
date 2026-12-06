"""Export the same research reconstruction used by the simulation viewer."""
import json
from pathlib import Path
import sys

import numpy as np

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT))
from backend.app.bathymetry import load_survey
from backend.app.reconstructed_sections import reconstruct


if __name__ == '__main__':
    geometry = json.loads((PROJECT / 'backend/data/survey_routes/r1.json').read_text(encoding='utf-8'))
    data = reconstruct(load_survey(), geometry['geometry'])
    output = PROJECT / 'outputs/reconstructed_sections_chau_doc_can_tho_2018'
    output.mkdir(exist_ok=True)
    (output / 'sections.json').write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    levels = np.asarray([row['elevationsM'] for row in data['sections']], dtype=float)
    np.savez_compressed(output / 'sections_grid.npz',
        chainage_km=np.asarray([row['chainageKm'] for row in data['sections']]),
        offsets_m=np.asarray(data['offsetsM']), elevation_hon_dau_m=levels,
        supported=np.isfinite(levels), reconstructed_not_observed=np.asarray(True))
    summary = {key: value for key, value in data.items() if key not in {'sections', 'displayedSourcePoints', 'offsetsM'}}
    summary['sectionCount'] = len(data['sections'])
    summary['geometrySource'] = geometry['geometrySource']
    summary['sourceLicense'] = 'CC BY-NC-SA 4.0'
    summary['gridCoverageMeaning'] = 'Supported cells in the 2 km reference swath, including areas outside river; not navigable-route coverage'
    (output / 'metadata.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'output': str(output), 'sections': len(data['sections']), 'sourcePoints': data['sourcePointCount'],
                      'supportedCells': data['supportedCellCount'], 'gridCells': data['totalCellCount']}))
