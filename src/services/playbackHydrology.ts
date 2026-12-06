import type { PlaybackHydrology, SimulationResult, WaterSample } from '../types/simulation';

const MISSING_SAMPLE: WaterSample = [null, null, null];

export function sampleForecast(
  times: number[], samples: WaterSample[] | undefined, target: number, timestepMinutes: number,
): WaterSample {
  if (!samples?.length || !Number.isFinite(target)) return MISSING_SAMPLE;
  let first = 0;
  let end = times.length;
  while (first < end) {
    const middle = (first + end) >>> 1;
    if (times[middle] < target) first = middle + 1;
    else end = middle;
  }
  if (times[first] === target) return samples[first] ?? MISSING_SAMPLE;
  const left = samples[first - 1];
  const right = samples[first];
  const interval = times[first] - times[first - 1];
  if (!left || !right || !(interval > 0 && interval <= timestepMinutes * 60_000 + 1000)) return MISSING_SAMPLE;
  const fraction = (target - times[first - 1]) / interval;
  return [0, 1, 2].map((index) => interpolateLevel(left[index], right[index], fraction)) as WaterSample;
}

export function interpolateLevel(left: number | null, right: number | null, fraction: number): number | null {
  if (fraction <= 0) return left;
  if (fraction >= 1) return right;
  return left === null || right === null ? null : left + (right - left) * fraction;
}

export function playbackTimes(hydrology: PlaybackHydrology | null | undefined): number[] {
  return hydrology?.timestamps.map((value) => Date.parse(value)) ?? [];
}

export function routeWaterAtTime(result: SimulationResult, times: number[], timestamp: string): WaterSample[] {
  const target = Date.parse(timestamp);
  return result.route.nodes.map(({ id }) => sampleForecast(
    times, result.playbackHydrology?.nodes[id], target, result.forecastRun.timestepMinutes,
  ));
}
