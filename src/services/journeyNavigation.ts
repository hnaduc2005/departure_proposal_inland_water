import type { JourneyVesselParameters } from '../types/simulation';

export interface JourneySelection {
  source?: 'recommendation';
  vesselParameters?: JourneyVesselParameters;
  routeId: string;
  vesselId: string;
  departureTime: string;
  forecastRunId: string;
  requiredUKC: number;
  fillBedGaps?: boolean;
  checkBridges?: boolean;
  speedStep?: number;
  contextVersion?: string;
}

export function openJourneySimulation(selection: JourneySelection) {
  sessionStorage.setItem('journey-simulation-selection', JSON.stringify(selection));
  window.dispatchEvent(new Event('open-journey-simulation'));
}

export function consumeJourneySelection(): JourneySelection | null {
  const value = sessionStorage.getItem('journey-simulation-selection');
  sessionStorage.removeItem('journey-simulation-selection');
  if (!value) return null;
  try { return JSON.parse(value) as JourneySelection; }
  catch { return null; }
}
