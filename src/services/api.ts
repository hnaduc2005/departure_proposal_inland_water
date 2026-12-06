import type { BathymetryStatus, NearestBedPoint } from '../types/bathymetry';
import type { BridgeCheck, JourneyVesselParameters } from '../types/simulation';

export interface Station {
  id: string;
  code: string;
  name: string;
  river: string;
  latitude: number;
  longitude: number;
  warning_level_1_m: number | null;
  warning_level_2_m: number | null;
  warning_level_3_m: number | null;
  warning_source_url: string | null;
  warning_source_note: string | null;
  active: boolean;
  current_level_m: number | null;
  previous_level_m: number | null;
  observed_at: string | null;
  trend: 'rising' | 'falling' | 'stable' | 'unknown';
  status: 'normal' | 'warning' | 'high_risk' | 'unknown';
}

export interface Observation {
  id: number;
  station_id: string;
  observed_at: string;
  water_level_m: number;
  quality_status: string;
  source: string;
  is_interpolated: boolean;
}

export interface PipelineRun {
  id: string;
  trigger: string;
  scheduled_for: string | null;
  started_at: string;
  finished_at: string | null;
  status: string;
  observations_received: number;
  observations_inserted: number;
  observations_rejected: number;
  forecasts_created: number;
  forecasts_evaluated: number;
  forecast_run_id: string | null;
  error_message: string | null;
}

export interface PipelineStatus {
  scheduler_enabled: boolean;
  scheduler_running: boolean;
  interval_minutes: number;
  next_run_at: string | null;
  last_run: PipelineRun | null;
}

export interface ForecastValue {
  station_id: string;
  target_at: string;
  predicted_level_m: number;
  lower_bound_m: number | null;
  upper_bound_m: number | null;
  actual_level_m: number | null;
  error_m: number | null;
}

export interface ForecastRun {
  mode: 'LIVE' | 'HISTORICAL';
  computed_at: string | null;
  model_name: string | null;
  model_version: string | null;
  engine: string | null;
  forecast_start_at: string | null;
  forecast_end_at: string | null;
  available: boolean;
  unavailable_reason: string | null;
  id: string;
  model_id: string;
  generated_at: string;
  data_cutoff_at: string | null;
  horizon_hours: number;
  input_observation_count: number;
  status: string;
  error_message: string | null;
  diagnostics: Record<string, unknown>;
  values: ForecastValue[];
}

export interface SpatialForecast {
  forecast_run_id: string;
  node_key: string;
  node_name: string;
  latitude: number;
  longitude: number;
  target_at: string;
  estimated_level_m: number;
  confidence_score: number;
  method: string;
}

export interface JourneyCheck {
  bridge_check?: BridgeCheck | null;
  assessment_level_m: number | null;
  assessment_bed_elevation_m: number | null;
  context_version: string | null;
  lower_bound_m: number | null;
  upper_bound_m: number | null;
  ukc_m: number | null;
  squat_m: number | null;
  required_ukc_m: number | null;
  waypoint: string;
  arrival_at: string;
  predicted_level_m: number | null;
  required_level_m: number | null;
  safety_margin_m: number | null;
  constraint_basis: string | null;
  constraint_source: string | null;
  status: string;
  reason: string | null;
}

export interface DecisionOption {
  rank: number | null;
  departure_at: string;
  eta_at: string;
  duration_minutes: number;
  feasible: boolean;
  status: string;
  score: number | null;
  minimum_safety_margin_m: number | null;
  bottleneck_name: string | null;
  rejection_reason: string | null;
  checks: JourneyCheck[];
}

export interface DecisionRun {
  comparison_departure_at?: string | null;
  forecast: ForecastRun | null;
  id: string;
  route_id: string;
  vessel_id: string;
  forecast_run_id: string | null;
  requested_at: string;
  status: string;
  selected_departure_at: string | null;
  selected_eta_at: string | null;
  explanations: string[];
  options: DecisionOption[];
  error_message: string | null;
}

export interface SimulationDecisionRequest {
  check_bridges?: boolean;
  deadline_at?: string;
  vessel_parameters?: JourneyVesselParameters;
  route_id: string;
  vessel_id: string;
  forecast_run_id?: string;
  context_version?: string;
  required_ukc_m: number;
  speed_step_kmh: number;
  fill_bed_gaps: boolean;
  search_start_at: string;
  search_end_at: string;
  step_minutes: number;
}

export interface Dashboard {
  simulation_forecast_run: ForecastRun | null;
  generated_at: string;
  data_mode: string;
  stations: Station[];
  observation_series: Array<Record<string, string | number>>;
  latest_forecast_run: ForecastRun | null;
  latest_decision: DecisionRun | null;
  pipeline_status: PipelineStatus;
  network: { nodes: number; edges: number; stations: number };
}

export interface Readiness {
  status: 'ready' | 'degraded';
  checked_at: string;
  scheduler: { ready: boolean; next_run_at: string | null };
  pipeline: { ready: boolean; last_run_id: string | null; last_status: string | null; age_minutes: number | null };
  model: { ready: boolean; id?: string; kind?: string; engine?: string; error?: string };
  stations: Record<string, { name: string; latest_observation_utc: string | null; age_minutes: number | null; fresh: boolean }>;
  providers: Record<string, { last_test_at: string | null; last_test_status: string | null; secret_configured: boolean; healthy: boolean }>;
  input_configuration: {
    ready: boolean;
    active_vessels: number;
    active_routes: number;
    incomplete_vessel_ids: string[];
    missing_waypoint_constraints: string[];
    research_proxy_waypoints: string[];
    advisory_only: boolean;
    catalog: string;
  };
  supplemental: { status: string; last_success_at?: string; last_error?: string | null };
  reasons: string[];
}

export interface VesselPayload {
  name: string;
  vessel_type: string;
  capacity_ton: number;
  capacity_teu: number | null;
  draft_m: number;
  speed_kmh: number;
  length_m: number | null;
  width_m: number | null;
  minimum_under_keel_clearance_m: number | null;
  configuration_basis: 'operator_input' | 'published_reference';
  source_url: string | null;
  source_note: string | null;
  active: boolean;
}

export interface Vessel extends VesselPayload {
  id: string;
  created_at: string;
  updated_at: string;
}

export interface RouteWaypoint {
  id: number;
  sequence: number;
  name: string;
  latitude: number;
  longitude: number;
  cumulative_distance_km: number;
  station_id: string | null;
  bottom_elevation_m: number | null;
  minimum_water_level_m: number | null;
  minimum_clearance_m: number | null;
  constraint_basis: 'unconfigured' | 'operator_input' | 'research_proxy' | 'official_operational_notice' | 'surveyed_bathymetry';
  constraint_source: string | null;
  constraint_note: string | null;
}

export interface Route {
  id: string;
  name: string;
  origin: string;
  destination: string;
  distance_km: number;
  active: boolean;
  waypoints: RouteWaypoint[];
}

export interface ProviderPayload {
  name: string;
  enabled: boolean;
  fixed_station_id: string | null;
  url: string;
  method: 'GET' | 'POST';
  response_format: 'json' | 'csv';
  records_path: string;
  station_code_field: string;
  timestamp_field: string;
  water_level_field: string;
  timestamp_format: string | null;
  source_timezone: string;
  water_level_unit: 'm' | 'cm' | 'mm';
  query_params: Record<string, unknown>;
  headers: Record<string, string>;
  station_mapping: Record<string, string>;
  auth_header_name: string | null;
  auth_env_var: string | null;
  timeout_seconds: number;
  verify_tls: boolean;
}

export interface Provider extends ProviderPayload {
  id: string;
  last_test_at: string | null;
  last_test_status: string | null;
  last_error: string | null;
  secret_configured: boolean;
}

export interface ProviderTestResult {
  success: boolean;
  received_records: number;
  valid_records: number;
  latest_observed_at: string | null;
  source_fresh: boolean | null;
  sample: Array<Record<string, unknown>>;
  error: string | null;
}

export interface SystemSettings {
  id: number;
  update_interval_minutes: number;
  input_window_hours: number;
  forecast_horizon_hours: number;
  confidence_level: number;
  safety_margin_m: number;
  short_gap_limit_minutes: number;
  minimum_plausible_level_m: number;
  maximum_plausible_level_m: number;
  risk_weight: number;
  waiting_time_weight: number;
  updated_at: string;
}

export type ModelImportKind = 'LSTM' | 'GNN_LSTM' | 'HYBRID';

export interface ModelVersion {
  forecast_scope: 'monitoring' | 'simulation';
  activation_allowed: boolean;
  activation_blocked_reason: string | null;
  simulation_compatible: boolean;
  id: string;
  name: string;
  kind: 'TEMPORAL' | 'SPATIAL' | 'SPATIOTEMPORAL';
  version: string;
  engine: string;
  status: string;
  active: boolean;
  dataset_version: string | null;
  input_window_steps: number | null;
  forecast_horizon_steps: number | null;
  time_step_minutes: number;
  created_at: string;
  latest_metric: {
    sample_count: number;
    mae_m: number | null;
    rmse_m: number | null;
    r2: number | null;
    calculated_at: string;
  } | null;
  benchmark_metric: {
    sample_values: number;
    mae_m: number;
    rmse_m: number;
    r2: number;
  } | null;
  artifact_validated: boolean;
}

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, init);
  if (!response.ok) {
    let message = `API trả về HTTP ${response.status}`;
    try {
      const payload = await response.json();
      message = typeof payload.detail === 'string' ? payload.detail : JSON.stringify(payload.detail ?? payload);
    } catch {
      // Keep the HTTP fallback message when the response is not JSON.
    }
    throw new ApiError(message, response.status);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

async function readinessRequest(): Promise<Readiness> {
  const response = await fetch('/api/readiness');
  const payload = await response.json();
  if (response.status !== 200 && response.status !== 503) {
    throw new ApiError(`API trả về HTTP ${response.status}`, response.status);
  }
  return payload as Readiness;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

export const api = {
  bathymetry: () => request<BathymetryStatus>('/bathymetry'),
  nearestBedPoint: (latitude: number, longitude: number, radiusM = 200) => {
    const params = new URLSearchParams({ latitude: String(latitude), longitude: String(longitude), radius_m: String(radiusM) });
    return request<NearestBedPoint>(`/bathymetry/nearest?${params}`);
  },
  dashboard: () => request<Dashboard>('/dashboard'),
  readiness: readinessRequest,
  stations: () => request<Station[]>('/stations'),
  observations: (params = '') => request<Observation[]>(`/observations${params}`),
  latestForecast: (stationId?: string) => request<ForecastRun | null>(`/forecasts/latest${stationId ? `?station_id=${encodeURIComponent(stationId)}` : ''}`),
  latestSimulationForecast: () => request<ForecastRun | null>('/forecasts/latest?scope=simulation'),
  latestSpatialForecast: (forecastRunId?: string) => request<SpatialForecast[]>(`/forecasts/spatial/latest${forecastRunId ? `?forecast_run_id=${encodeURIComponent(forecastRunId)}` : ''}`),
  models: () => request<ModelVersion[]>('/models'),
  vessels: () => request<Vessel[]>('/vessels'),
  createVessel: (payload: VesselPayload & { id?: string }) => request<Vessel>('/vessels', json('POST', payload)),
  updateVessel: (id: string, payload: VesselPayload) => request<Vessel>(`/vessels/${encodeURIComponent(id)}`, json('PUT', payload)),
  disableVessel: (id: string) => request<void>(`/vessels/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  routes: () => request<Route[]>('/routes'),
  updateRoute: (id: string, payload: Omit<Route, 'id' | 'waypoints'> & { waypoints: Array<Omit<RouteWaypoint, 'id'>> }) => request<Route>(`/routes/${encodeURIComponent(id)}`, json('PUT', payload)),
  settings: () => request<SystemSettings>('/config/system'),
  updateSettings: (payload: Omit<SystemSettings, 'id' | 'updated_at'>) => request<SystemSettings>('/config/system', json('PUT', payload)),
  providers: () => request<Provider[]>('/config/providers'),
  createProvider: (payload: ProviderPayload & { id?: string }) => request<Provider>('/config/providers', json('POST', payload)),
  updateProvider: (id: string, payload: ProviderPayload) => request<Provider>(`/config/providers/${encodeURIComponent(id)}`, json('PUT', payload)),
  deleteProvider: (id: string) => request<void>(`/config/providers/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  testProvider: (id: string) => request<ProviderTestResult>(`/config/providers/${encodeURIComponent(id)}/test`, { method: 'POST' }),
  runPipeline: () => request<PipelineRun>('/pipeline/run', { method: 'POST' }),
  pipelineStatus: () => request<PipelineStatus>('/pipeline/status'),
  recommend: (payload: { route_id: string; vessel_id: string; search_start_at: string; search_end_at: string; step_minutes: number; deadline_at?: string; forecast_run_id?: string; required_ukc_m?: number }) => request<DecisionRun>('/decisions/recommend', json('POST', payload)),
  latestDecision: () => request<DecisionRun | null>('/decisions/latest'),
  compareSimulatedDepartures: (payload: SimulationDecisionRequest) => request<DecisionRun>('/decisions/simulation', json('POST', payload)),
  importModel: (file: File, name: string, kind: ModelImportKind, version: string) => {
    const params = new URLSearchParams({ name, kind, version });
    return request<ModelVersion>(`/models/import?${params}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/zip' },
      body: file,
    });
  },
  activateModel: (id: string) => request<ModelVersion>(`/models/${encodeURIComponent(id)}/activate`, { method: 'POST' }),
};

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return 'Chưa có dữ liệu';
  return new Intl.DateTimeFormat('vi-VN', {
    dateStyle: 'short',
    timeStyle: 'short',
    timeZone: 'Asia/Ho_Chi_Minh',
  }).format(new Date(value));
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return '--:--';
  return new Intl.DateTimeFormat('vi-VN', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: 'Asia/Ho_Chi_Minh',
  }).format(new Date(value));
}

export function localInputValue(date = new Date()): string {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

export function decisionStatusLabel(status: string): string {
  return ({ completed: 'Đã đánh giá', insufficient_data: 'Chưa đủ dữ liệu', no_feasible_option: 'Không có giờ khởi hành đạt ngưỡng', rejected: 'Không đạt ngưỡng', failed: 'Không đạt ngưỡng', sufficient: 'Đạt ngưỡng', caution: 'Đạt có cảnh báo', feasible: 'Đạt ngưỡng giả định' } as Record<string, string>)[status] ?? status;
}
