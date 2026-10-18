/**
 * Frontend contracts for pluggable machine-learning model execution.
 * Operational metadata and predictions are supplied by the backend registry.
 */

export interface ModelMetadata {
  id: string;
  name: string;
  type: 'LSTM' | 'GNN' | 'GNN_LSTM';
  version: string;
  status: 'Operational' | 'Demo' | 'Not Connected' | 'Imported';
  dataset: string;
  inputWindow: string;
  forecastHorizon: string;
  timeStep: string;
  metrics: {
    rmse: number;
    mae: number;
    r2: number;
  };
  lastUpdated: string;
  graphVersion?: string;
  nodeCount?: number;
  edgeCount?: number;
}

export interface ForecastPoint {
  timestamp: string;
  stationId: string;
  stationName: string;
  observedLevel?: number;
  predictedLevel: number;
  lowerBound?: number;
  upperBound?: number;
}

export interface SpatialNodePrediction {
  nodeId: string;
  nodeName: string;
  lat: number;
  lng: number;
  riverName: string;
  estimatedWaterLevel: number;
  confidenceScore: number;
  status: 'Normal' | 'Warning' | 'HighRisk';
}

export interface ForecastResult {
  modelId: string;
  generatedAt: string;
  horizonHours: number;
  stationForecasts: ForecastPoint[];
  spatialNodeEstimations?: SpatialNodePrediction[];
}

export interface ModelRunner {
  getMetadata(): ModelMetadata;
  predict(stationId: string, horizonHours: number): Promise<ForecastResult>;
  importModelZip(file: File): Promise<boolean>;
}
