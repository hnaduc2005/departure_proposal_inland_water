import type { JourneyVesselParameters, SimulationVessel } from '../types/simulation';

export type VesselParametersDraft = Record<keyof JourneyVesselParameters, string>;

export function vesselParametersDraft(vessel: JourneyVesselParameters | SimulationVessel): VesselParametersDraft {
  return {
    lengthM: String(vessel.lengthM ?? ''), widthM: String(vessel.widthM ?? ''),
    draftM: String(vessel.draftM ?? ''), speedKmh: String(vessel.speedKmh ?? ''),
    airDraftM: String(vessel.airDraftM ?? ''),
  };
}

export function parseVesselParameters(draft: VesselParametersDraft | null): JourneyVesselParameters | undefined {
  if (!draft) return undefined;
  const lengthM = Number(draft.lengthM), widthM = Number(draft.widthM);
  const draftM = Number(draft.draftM), speedKmh = Number(draft.speedKmh);
  if (![lengthM, widthM, draftM, speedKmh].every(value => Number.isFinite(value) && value > 0)) {
    throw new Error('Nhập chiều dài, chiều rộng, mớn nước và tốc độ tàu lớn hơn 0.');
  }
  if (widthM > lengthM) throw new Error('Chiều rộng tàu không được lớn hơn chiều dài.');
  if (draftM > 20) throw new Error('Mớn nước tàu không được vượt quá 20 m.');
  if (speedKmh > 100) throw new Error('Tốc độ tàu không được vượt quá 100 km/h.');
  const airDraftM = draft.airDraftM.trim() ? Number(draft.airDraftM) : null;
  if (airDraftM !== null && (!Number.isFinite(airDraftM) || airDraftM <= 0)) {
    throw new Error('Chiều cao trên mặt nước phải lớn hơn 0, hoặc để trống khi chưa có dữ liệu.');
  }
  return { lengthM, widthM, draftM, speedKmh, airDraftM };
}

export function sameVesselParameters(draft: VesselParametersDraft | null, parameters?: JourneyVesselParameters): boolean {
  try {
    const current = parseVesselParameters(draft);
    if (!current || !parameters) return current === parameters;
    return current.lengthM === parameters.lengthM && current.widthM === parameters.widthM
      && current.draftM === parameters.draftM && current.speedKmh === parameters.speedKmh
      && (current.airDraftM ?? null) === (parameters.airDraftM ?? null);
  }
  catch { return false; }
}
