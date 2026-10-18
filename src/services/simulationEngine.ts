import type {
  CurrentSimulationState,
  EvaluatedSimulationNode,
  SimulationResult,
} from '../types/simulation';

/**
 * Playback projection only. Engineering calculations are returned by the
 * Python simulation engine; this helper selects/interpolates the current
 * backend-computed state for the UI and 3D scene.
 */
export function getCurrentSimulationState(
  result: SimulationResult,
  elapsedMinutes: number,
): CurrentSimulationState {
  const safeElapsed = Math.max(0, Math.min(result.totalTravelTimeMinutes, elapsedMinutes));
  let nextIndex = result.nodes.findIndex(
    (node) => node.cumulativeTravelTimeMinutes >= safeElapsed,
  );
  if (nextIndex < 0) nextIndex = result.nodes.length - 1;
  if (nextIndex === 0 && safeElapsed > 0) nextIndex = 1;

  const previousNode: EvaluatedSimulationNode = result.nodes[Math.max(0, nextIndex - 1)];
  const nextNode: EvaluatedSimulationNode = result.nodes[nextIndex];
  const segment = nextIndex > 0 ? result.segments[nextIndex - 1] : result.segments[0] ?? null;
  const segmentStart = previousNode.cumulativeTravelTimeMinutes;
  const segmentEnd = Math.max(nextNode.cumulativeTravelTimeMinutes, segmentStart + 0.001);
  const localProgress = nextIndex === 0
    ? 0
    : Math.max(0, Math.min(1, (safeElapsed - segmentStart) / (segmentEnd - segmentStart)));
  const distanceKm = previousNode.distanceFromStartKm
    + (nextNode.distanceFromStartKm - previousNode.distanceFromStartKm) * localProgress;
  const interpolateNullable = (from: number | null, to: number | null) => {
    if (from === null || to === null) return to ?? from;
    return from + (to - from) * localProgress;
  };

  return {
    simulationTime: new Date(
      new Date(result.departureTime).getTime() + safeElapsed * 60_000,
    ).toISOString(),
    segment,
    previousNode,
    nextNode,
    distanceKm,
    routeProgress: result.totalDistanceKm > 0 ? distanceKm / result.totalDistanceKm : 0,
    speedKmh: segment?.recommendedSpeedKmh ?? 0,
    waterLevelM: interpolateNullable(previousNode.waterLevelM, nextNode.waterLevelM),
    squatM: segment?.squatM ?? null,
    ukcM: segment?.ukcM ?? null,
    status: segment?.status ?? nextNode.status,
  };
}
