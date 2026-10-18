import type { ForecastRun } from '../types/simulation';
import { simulationApi } from './simulationApi';

export const forecastService = {
  listGnnLstmRuns: (): Promise<ForecastRun[]> => simulationApi.getForecastRuns(),
};
