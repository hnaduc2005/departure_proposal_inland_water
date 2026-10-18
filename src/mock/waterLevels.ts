export interface WaterLevelTimePoint {
  time: string;
  tanChau: number;
  chauDoc: number;
  vamNao: number;
  myThuan: number;
  canTho: number;
}

// Generate realistic semi-diurnal tidal & river flow water level data for 24h (15-min intervals summary)
export const WATER_LEVEL_SERIES: WaterLevelTimePoint[] = [
  { time: '00:00', tanChau: 2.30, chauDoc: 2.10, vamNao: 1.65, myThuan: 1.10, canTho: 1.15 },
  { time: '02:00', tanChau: 2.45, chauDoc: 2.22, vamNao: 1.82, myThuan: 1.35, canTho: 1.40 },
  { time: '04:00', tanChau: 2.62, chauDoc: 2.35, vamNao: 1.98, myThuan: 1.58, canTho: 1.65 },
  { time: '06:00', tanChau: 2.75, chauDoc: 2.44, vamNao: 2.10, myThuan: 1.72, canTho: 1.80 },
  { time: '08:00', tanChau: 2.82, chauDoc: 2.48, vamNao: 2.18, myThuan: 1.68, canTho: 1.75 },
  { time: '10:00', tanChau: 2.78, chauDoc: 2.45, vamNao: 2.12, myThuan: 1.48, canTho: 1.52 },
  { time: '12:00', tanChau: 2.85, chauDoc: 2.42, vamNao: 2.15, myThuan: 1.68, canTho: 1.72 },
  { time: '14:00', tanChau: 2.92, chauDoc: 2.50, vamNao: 2.25, myThuan: 1.82, canTho: 1.88 },
  { time: '16:00', tanChau: 2.98, chauDoc: 2.55, vamNao: 2.32, myThuan: 1.92, canTho: 1.95 },
  { time: '18:00', tanChau: 2.88, chauDoc: 2.47, vamNao: 2.22, myThuan: 1.75, canTho: 1.80 },
  { time: '20:00', tanChau: 2.72, chauDoc: 2.36, vamNao: 2.05, myThuan: 1.45, canTho: 1.50 },
  { time: '22:00', tanChau: 2.50, chauDoc: 2.22, vamNao: 1.85, myThuan: 1.22, canTho: 1.28 },
];
