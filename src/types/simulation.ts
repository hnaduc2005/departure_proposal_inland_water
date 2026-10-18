export type SimulationCondition = 'SAFE' | 'WARNING' | 'RESTRICTED' | 'INSUFFICIENT_DATA';
export type JourneyOverallStatus = 'SUITABLE' | 'CAUTION' | 'RESTRICTED' | 'INSUFFICIENT_DATA';

export interface Position3D {
  x: number;
  y: number;
  z: number;
}

export interface SimulationNodeDefinition {
  id: string;
  routeId: string;
  index: number;
  sequence: number;
  name: string;
  latitude: number;
  longitude: number;
  distanceFromStartKm: number;
  position3D: Position3D;
  channelBedElevationM: number;
  riverWidthScene: number;
  baseWaterLevelM: number;
  bathymetrySource: 'MOCK';
}

export interface SimulationSegmentDefinition {
  id: string;
  routeId: string;
  index: number;
  sequence: number;
  name: string;
  startNodeId: string;
  endNodeId: string;
  lengthKm: number;
  minSpeedKmh: number;
  maxSpeedKmh: number;
  defaultSpeedKmh: number;
  channelBedElevationM: number;
  classification: 'DEEP' | 'MEDIUM' | 'SHALLOW' | 'BOTTLENECK';
  bathymetrySource: 'MOCK';
}

export interface SpeedCandidateEvaluation {
  speedKmh: number;
  travelTimeMinutes: number;
  arrivalTime: string;
  waterLevelM: number | null;
  availableDepthM: number | null;
  draftM: number | null;
  squatM: number | null;
  ukcM: number | null;
  requiredUKCM: number;
  passes: boolean;
  status: SimulationCondition;
}

export interface SimulationSegment extends SimulationSegmentDefinition {
  initialSpeedKmh: number;
  recommendedSpeedKmh: number;
  averageSpeedKmh: number;
  travelTimeMinutes: number;
  arrivalTime: string;
  waterLevelM: number | null;
  availableDepthM: number | null;
  draftM: number | null;
  initialSquatM: number | null;
  squatM: number | null;
  initialUKCM: number | null;
  ukcM: number | null;
  requiredUKCM: number;
  status: SimulationCondition;
  speedAdjusted: boolean;
  timeIncreaseMinutes: number;
  reason: string;
  candidateEvaluations: SpeedCandidateEvaluation[];
  dataMode: 'MOCK';
}

export interface SimulationRoute {
  id: string;
  name: string;
  riverName: string;
  river: string;
  startName: string;
  destinationName: string;
  origin: string;
  destination: string;
  totalLengthKm: number;
  bathymetrySource: 'MOCK';
  geometry: [number, number][];
  nodes: SimulationNodeDefinition[];
  segments: SimulationSegmentDefinition[];
}

export interface SimulationVessel {
  id: string;
  name: string;
  type: string;
  lengthM: number;
  widthM: number;
  draftM: number;
  minSpeedKmh: number;
  maxSpeedKmh: number;
  defaultSpeedKmh: number;
  speedKmh: number;
  dataSource: 'MOCK';
}

export interface ForecastRun {
  id: string;
  modelName: 'GNN-LSTM';
  forecastStartTime: string;
  horizonMinutes: number;
  timestepMinutes: number;
  createdAt: string;
  status: 'COMPLETED';
  dataSource: 'MOCK';
  sourceStations: string[];
}

export interface ForecastValue {
  runId: string;
  nodeId: string;
  timestamp: string;
  waterLevel: number;
  dataSource: 'MOCK_GNN_LSTM';
}

export interface EvaluatedSimulationNode {
  nodeId: string;
  sequence: number;
  name: string;
  latitude: number;
  longitude: number;
  position3D: Position3D;
  arrivalTime: string;
  cumulativeTravelTimeMinutes: number;
  distanceFromStartKm: number;
  waterLevelM: number | null;
  channelBedElevationM: number | null;
  availableDepthM: number | null;
  vesselDraftM: number | null;
  squatM: number | null;
  ukcM: number | null;
  requiredUKCM: number;
  status: SimulationCondition;
  reason: string;
  dataMode: 'MOCK';
}

export interface SimulationConfiguration {
  requiredUKC: number;
  speedStep: number;
  simulationMode: 'DEMO';
}

export interface SimulationDefaults {
  routeId: string;
  vesselId: string;
  departureTime: string;
  forecastRunId: string;
  configuration: SimulationConfiguration;
}

export interface SimulationConfig {
  dataMode: 'MOCK';
  dataNotice: string;
  model: 'GNN-LSTM';
  routes: SimulationRoute[];
  vessels: SimulationVessel[];
  forecastRuns: ForecastRun[];
  defaults: SimulationDefaults;
}

export interface SimulationRunRequest {
  routeId: string;
  vesselId: string;
  departureTime: string;
  forecastRunId: string;
  configuration: SimulationConfiguration;
}

export interface TimelineEvent {
  nodeId: string;
  name: string;
  time: string;
  distanceKm: number;
  waterLevelM: number | null;
  status: SimulationCondition;
}

export interface SimulationWarning {
  id: string;
  segmentId: string;
  severity: SimulationCondition;
  title: string;
  message: string;
  arrivalTime: string;
}

export interface SimulationSummary {
  departure: string;
  eta: string;
  totalDistanceKm: number;
  totalTravelTimeMinutes: number;
  averageSpeedKmh: number;
  minimumUKCM: number | null;
  minimumSpeedKmh: number | null;
  maximumSpeedKmh: number | null;
  warningCount: number;
  restrictedCount: number;
  insufficientDataCount: number;
  speedAdjustmentCount: number;
  overallStatus: JourneyOverallStatus;
}

export interface DataQuality {
  forecast: 'MOCK';
  bathymetry: 'MOCK';
  vessel: 'MOCK';
  squat: 'MOCK';
  ukcRule: 'SCENARIO';
}

export interface SimulationResult {
  id: string;
  simulationId: string;
  model: 'GNN-LSTM';
  dataMode: 'MOCK';
  dataNotice: string;
  route: SimulationRoute;
  vessel: SimulationVessel;
  forecastRun: ForecastRun;
  departureTime: string;
  eta: string;
  totalDistanceKm: number;
  totalTravelTimeMinutes: number;
  averageSpeedKmh: number;
  minimumUKC: number | null;
  nodes: EvaluatedSimulationNode[];
  segments: SimulationSegment[];
  timeline: TimelineEvent[];
  speedProfile: Array<{
    segmentId: string;
    segment: string;
    lengthKm: number;
    initialSpeedKmh: number;
    recommendedSpeedKmh: number;
    travelTimeMinutes: number;
    waterLevelM: number | null;
    availableDepthM: number | null;
    draftM: number | null;
    squatM: number | null;
    ukcM: number | null;
    requiredUKCM: number;
    status: SimulationCondition;
  }>;
  warnings: SimulationWarning[];
  summary: SimulationSummary;
  configuration: SimulationConfiguration;
  dataQuality: DataQuality;
  downstreamRecalculated: boolean;
  generatedAt: string;
}

export interface WaterLevelReading {
  nodeId: string;
  timestamp: string;
  waterLevelM: number | null;
  interpolation: 'LINEAR_15_MINUTE';
  model: 'GNN-LSTM';
  dataMode: 'MOCK';
}

export interface CurrentSimulationState {
  simulationTime: string;
  segment: SimulationSegment | null;
  previousNode: EvaluatedSimulationNode;
  nextNode: EvaluatedSimulationNode;
  distanceKm: number;
  routeProgress: number;
  speedKmh: number;
  waterLevelM: number | null;
  squatM: number | null;
  ukcM: number | null;
  status: SimulationCondition;
}
