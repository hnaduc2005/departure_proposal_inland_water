import { useEffect, useState } from 'react';
import { api, type DecisionRun, type SimulationDecisionRequest } from '../services/api';
import type { SimulationDefaults } from '../types/simulation';

export type DepartureScenario = SimulationDefaults & {
  contextVersion?: string;
  forecastStart?: string | null;
  forecastEnd?: string | null;
};

export function departureWindow(scenario: DepartureScenario): SimulationDecisionRequest {
  return {
    route_id: scenario.routeId, vessel_id: scenario.vesselId,
    vessel_parameters: scenario.vesselParameters,
    forecast_run_id: scenario.forecastRunId || undefined, context_version: scenario.contextVersion,
    required_ukc_m: scenario.configuration.requiredUKC, speed_step_kmh: scenario.configuration.speedStep,
    fill_bed_gaps: scenario.configuration.fillBedGaps === true,
    check_bridges: scenario.configuration.checkBridges === true,
    search_start_at: new Date(scenario.departureTime).toISOString(),
    search_end_at: new Date(Date.parse(scenario.departureTime) + 12 * 3_600_000).toISOString(),
    step_minutes: 30,
  };
}

export function displayedOption(run: DecisionRun | null) {
  return run?.options.find(option => option.rank === 1)
    ?? run?.options.find(option => option.departure_at === run.comparison_departure_at);
}

const pending = new Map<string, Promise<DecisionRun>>();

export function useSimulatedDepartures(request: SimulationDecisionRequest | null, revision = 0) {
  const key = request ? JSON.stringify(request) : '';
  const [state, setState] = useState<{ key: string; revision: number; result?: DecisionRun; error?: string }>();
  useEffect(() => {
    if (!key) return;
    let active = true;
    let promise = pending.get(key);
    if (!promise) {
      promise = api.compareSimulatedDepartures(JSON.parse(key)).finally(() => pending.delete(key));
      pending.set(key, promise);
    }
    promise.then(result => { if (active) setState({ key, revision, result }); },
      reason => { if (active) setState({ key, revision, error: reason instanceof Error ? reason.message : 'Không tính được đề xuất.' }); });
    return () => { active = false; };
  }, [key, revision]);
  const current = state?.key === key && state.revision === revision ? state : undefined;
  return { result: current?.result ?? null, error: current?.error, running: !!key && !current };
}
