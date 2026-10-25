export interface JourneySelection {
  routeId: string;
  vesselId: string;
  departureTime: string;
  forecastRunId: string;
  requiredUKC: number;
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
