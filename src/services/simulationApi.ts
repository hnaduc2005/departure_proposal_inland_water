import type {
  ForecastRun,
  SimulationConfig,
  SimulationResult,
  SimulationRunRequest,
  WaterLevelReading,
} from '../types/simulation';
import { api } from './api';

class SimulationApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/simulation${path}`, { ...init, signal: init?.signal ?? AbortSignal.timeout(90_000) });
  } catch (error) {
    if (error instanceof DOMException && ['AbortError', 'TimeoutError'].includes(error.name)) {
      throw new SimulationApiError('Dữ liệu mô phỏng phản hồi quá chậm. Hãy kiểm tra backend và thử tải lại.', 408);
    }
    throw error;
  }
  if (!response.ok) {
    let message = `API mô phỏng trả về HTTP ${response.status}`;
    try {
      const payload = await response.json() as { detail?: string };
      if (payload.detail) message = payload.detail;
    } catch {
      // Preserve the HTTP fallback for non-JSON errors.
    }
    throw new SimulationApiError(message, response.status);
  }
  return response.json() as Promise<T>;
}

export const simulationApi = {
  refreshForecast: () => api.runPipeline(),
  getConfig: () => request<SimulationConfig>('/config'),

  run: (payload: SimulationRunRequest) => request<SimulationResult>('/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...payload, includePlaybackHydrology: true, includeLongitudinalProfile: true }),
  }),

  get: (simulationId: string) => request<SimulationResult>(`/${simulationId}`),

  reset: (simulationId: string) => request<SimulationResult>(`/${simulationId}/reset`, {
    method: 'POST',
  }),

  getForecastRuns: async () => {
    const response = await fetch('/api/forecast/runs');
    if (!response.ok) throw new SimulationApiError('Không tải được lượt dự báo của mô hình đang chọn', response.status);
    return response.json() as Promise<ForecastRun[]>;
  },

  getWaterLevel: (nodeId: string, timestamp: string, forecastRunId: string) => {
    const params = new URLSearchParams({ node_id: nodeId, timestamp, forecast_run_id: forecastRunId });
    return request<WaterLevelReading>(`/water-level?${params}`);
  },
};

export function toSimulationDateTimeInput(value: string): string {
  return new Date(Date.parse(value) + 7 * 3_600_000).toISOString().slice(0, 16);
}

export function parseSimulationDateTime(value: string): number {
  return Date.parse(`${value}+07:00`);
}

export function formatSimulationTime(value: string): string {
  return new Intl.DateTimeFormat('vi-VN', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: 'Asia/Ho_Chi_Minh',
  }).format(new Date(value));
}

export function formatDuration(totalMinutes: number): string {
  const rounded = Math.round(totalMinutes);
  const hours = Math.floor(rounded / 60);
  const minutes = rounded % 60;
  return hours ? `${hours} giờ ${minutes ? `${minutes} phút` : ''}`.trim() : `${minutes} phút`;
}

export function formatMetric(value: number | null, unit: string, digits = 2): string {
  return value === null ? '—' : `${value.toFixed(digits)} ${unit}`;
}
