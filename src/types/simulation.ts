export type SimulationCondition = 'SAFE' | 'WARNING' | 'RESTRICTED' | 'INSUFFICIENT_DATA';
export type JourneyOverallStatus = 'SUITABLE' | 'CAUTION' | 'RESTRICTED' | 'INSUFFICIENT_DATA';

export interface Position3D {
  x: number;
  y: number;
  z: number;
}

export type BathymetrySource = 'MOCK' | 'ASSUMED' | 'SURVEY_POINTS';

export interface SurveyIntegration {
  bedMatchingMethod?: 'RADIUS_MAX' | 'VESSEL_CORRIDOR_TIN';
  footprintWidthM?: number | null;
  available: boolean;
  issue: string | null;
  datumAligned: boolean;
  datumReferenceStationCount?: number;
  datumRequiredStationCount?: number;
  unverifiedDatumStations?: string[];
  assessmentEligible: boolean;
  coveragePercent: number;
  sampleCount: number;
  supportedSampleCount: number;
  geometrySource?: string;
  geometrySourceUrl?: string;
  surveyYear?: number;
  sourceUrl?: string;
  license?: string;
  datum?: string;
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
  channelBedElevationM: number | null;
  riverWidthScene: number;
  baseWaterLevelM: number;
  bathymetrySource: BathymetrySource;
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
  channelBedElevationM: number | null;
  classification: 'DEEP' | 'MEDIUM' | 'SHALLOW' | 'BOTTLENECK' | 'UNKNOWN';
  bathymetrySource: BathymetrySource;
  coveragePercent?: number;
  assessmentEligible?: boolean;
  bathymetryIssue?: string | null;
}

export interface SpeedCandidateEvaluation {
  speedKmh: number;
  travelTimeMinutes: number;
  arrivalTime: string;
  waterLevelM: number | null;
  lowerWaterLevelM?: number | null;
  upperWaterLevelM?: number | null;
  assessmentWaterLevelM?: number | null;
  assessmentBedElevationM?: number | null;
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
  lowerWaterLevelM?: number | null;
  upperWaterLevelM?: number | null;
  assessmentWaterLevelM?: number | null;
  assessmentBedElevationM?: number | null;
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
  dataMode: 'MOCK' | 'LIVE_WITH_ASSUMPTIONS' | 'HISTORICAL_WITH_ASSUMPTIONS';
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
  bathymetrySource: BathymetrySource;
  surveyIntegration?: SurveyIntegration;
  geometryChainageKm?: number[];
  geometry: [number, number][];
  nodes: SimulationNodeDefinition[];
  segments: SimulationSegmentDefinition[];
}

export interface SimulationVessel {
  airDraftAssumed?: boolean;
  airDraftM?: number | null;
  id: string;
  name: string;
  type: string;
  lengthM: number | null;
  widthM: number | null;
  draftM: number;
  minSpeedKmh: number;
  maxSpeedKmh: number;
  defaultSpeedKmh: number;
  speedKmh: number;
  requiredUKCM: number | null;
  sourceUrl: string | null;
  sourceNote: string | null;
  dataSource: string;
}

export interface ForecastRun {
  mode: 'LIVE' | 'HISTORICAL';
  referenceTime: string | null;
  computedAt: string | null;
  id: string;
  modelName: string;
  modelId: string | null;
  modelVersion: string | null;
  engine: string | null;
  forecastEndTime: string | null;
  available: boolean;
  unavailableReason: string | null;
  forecastStartTime: string | null;
  horizonMinutes: number;
  timestepMinutes: number;
  createdAt: string | null;
  status: string;
  dataSource: string;
  sourceStations: string[];
}

export interface ForecastValue {
  runId: string;
  nodeId: string;
  timestamp: string;
  waterLevel: number | null;
  dataSource: 'MODEL_IDW';
}

export interface EvaluatedSimulationNode {
  bathymetrySource?: BathymetrySource;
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
  lowerWaterLevelM?: number | null;
  upperWaterLevelM?: number | null;
  assessmentWaterLevelM?: number | null;
  assessmentBedElevationM?: number | null;
  channelBedElevationM: number | null;
  availableDepthM: number | null;
  vesselDraftM: number | null;
  squatM: number | null;
  ukcM: number | null;
  requiredUKCM: number;
  status: SimulationCondition;
  reason: string;
  dataMode: 'MOCK' | 'LIVE_WITH_ASSUMPTIONS' | 'HISTORICAL_WITH_ASSUMPTIONS';
}

export interface SimulationConfiguration {
  fillBedGaps?: boolean;
  checkBridges?: boolean;
  requiredUKC: number;
  speedStep: number;
  simulationMode: 'LIVE' | 'HISTORICAL' | 'AUTO';
}

export interface JourneyVesselParameters {
  lengthM: number;
  widthM: number;
  draftM: number;
  speedKmh: number;
  airDraftM?: number | null;
}

export interface SimulationDefaults {
  vesselParameters?: JourneyVesselParameters;
  routeId: string;
  vesselId: string;
  departureTime: string;
  forecastRunId: string;
  configuration: SimulationConfiguration;
}

export interface SimulationConfig {
  pipelineIssue?: string | null;
  dataMode: 'MOCK' | 'LIVE_WITH_ASSUMPTIONS' | 'HISTORICAL_WITH_ASSUMPTIONS';
  dataNotice: string;
  forecastIssue?: string | null;
  model: string;
  routes: SimulationRoute[];
  vessels: SimulationVessel[];
  forecastRuns: ForecastRun[];
  defaults: SimulationDefaults;
}

export interface SimulationRunRequest {
  vesselParameters?: JourneyVesselParameters;
  pinForecast?: boolean;
  contextVersion?: string;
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
  lowerWaterLevelM?: number | null;
  upperWaterLevelM?: number | null;
  assessmentWaterLevelM?: number | null;
  assessmentBedElevationM?: number | null;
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

export type WaterSample = [predicted: number | null, lower: number | null, upper: number | null];

export interface PlaybackHydrology {
  stationDatum?: string;
  nodeDatum?: string;
  timestamps: string[];
  nodes: Record<string, WaterSample[]>;
  stations: Record<string, WaterSample[]>;
}

export interface SurveySection {
  chainageKm: number;
  points: [offsetM: number, elevationM: number][];
}

export interface NavigationBridge {
  referenceWaterLevelM?: number | null;
  id: string;
  name: string;
  source: string;
  datum: string;
  chainageKm: number;
  deckLengthM: number;
  spanWidthM: number;
  soffitElevationM: number;
  minimumAirGapM: number | null;
  assumed?: boolean;
  assumptionNote?: string | null;
  requiredLateralClearanceM?: number;
}

export interface BridgeCheck {
  airDraftM?: number | null;
  airDraftAssumed?: boolean;
  bridgeId: string;
  name: string;
  chainageKm: number;
  stopChainageKm: number;
  stopElapsedMinutes: number;
  entryTime: string;
  arrivalTime: string;
  exitTime: string;
  status: SimulationCondition;
  assumed: boolean;
  assumptionNote?: string | null;
  assessmentWaterLevelM?: number | null;
  requiredAirGapM?: number | null;
  airGapM?: number | null;
  verticalMarginM?: number | null;
  lateralMarginM?: number | null;
  minimumSafetyMarginM: number | null;
  reason: string;
}

export interface LongitudinalProfile {
  reconstructedBed?: ReconstructedBed | null;
  waterDatum: string;
  waterDatumSource: string;
  bed: { datum: string; source: string; sections: SurveySection[] } | null;
  sampledBed?: {
    matchingMethod?: 'RADIUS_MAX' | 'VESSEL_CORRIDOR_TIN';
    vesselWidthM?: number | null;
    vesselLengthM?: number;
    datum: string; source: string; sourceUrl: string; surveyYear: number; radiusM: number; stepM: number;
    samples: { chainageKm: number; elevationM: number | null; shallowestElevationM: number | null;
      nearestDistanceM: number; supportCount: number; recordId: number | null;
      cellStartKm?: number; cellEndKm?: number }[];
  };
  bridges: NavigationBridge[];
  vesselHeight: { airDraftM: number; source: string } | null;
}

export interface ReconstructedBed {
  datum: string;
  source: string;
  sourceUrl: string;
  surveyYear: number;
  method: 'BOUNDED_LINEAR_TIN';
  usedInAssessment: false;
  alongStepM: number;
  lateralStepM: number;
  supportRadiusM: number;
  maximumTriangleEdgeM: number;
  offsetsM: number[];
  sourcePointCount: number;
  displayedSourcePoints: [chainageKm: number, offsetM: number, elevationM: number, recordId: number][];
  supportedCellCount: number;
  totalCellCount: number;
  coveragePercent: number;
  sections: { chainageKm: number; elevationsM: (number | null)[] }[];
  notice: string;
}

export interface DataQuality {
  forecast: 'MODEL' | 'UNAVAILABLE';
  bathymetry: BathymetrySource;
  vessel: string;
  squat: 'ASSUMED_FORMULA';
  ukcRule: 'LOWER_BOUND_SCENARIO';
}

export interface SimulationResult {
  bridgeChecks?: BridgeCheck[];
  vesselParameters?: JourneyVesselParameters;
  contextVersion?: string;
  id: string;
  simulationId: string;
  model: string;
  dataMode: 'MOCK' | 'LIVE_WITH_ASSUMPTIONS' | 'HISTORICAL_WITH_ASSUMPTIONS';
  dataNotice: string;
  forecastIssue?: string | null;
  playbackHydrology?: PlaybackHydrology | null;
  longitudinalProfile?: LongitudinalProfile | null;
  longitudinalProfileIssue?: string | null;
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
  lowerWaterLevelM?: number | null;
  upperWaterLevelM?: number | null;
  assessmentWaterLevelM?: number | null;
  assessmentBedElevationM?: number | null;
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
  lowerWaterLevelM?: number | null;
  upperWaterLevelM?: number | null;
  assessmentWaterLevelM?: number | null;
  assessmentBedElevationM?: number | null;
  interpolation: 'LINEAR_15_MINUTE_IDW';
  model: string;
  dataMode: 'MOCK' | 'LIVE_WITH_ASSUMPTIONS' | 'HISTORICAL_WITH_ASSUMPTIONS';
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
  lowerWaterLevelM?: number | null;
  upperWaterLevelM?: number | null;
  assessmentWaterLevelM?: number | null;
  assessmentBedElevationM?: number | null;
  squatM: number | null;
  ukcM: number | null;
  status: SimulationCondition;
}
