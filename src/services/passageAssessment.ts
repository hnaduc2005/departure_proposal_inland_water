import type { SimulationResult, SimulationSegment } from '../types/simulation';

export interface PassageAssessment {
  segment: SimulationSegment;
  from: number;
  to: number;
  startMinutes: number;
  endMinutes: number;
}

/** Preserve the engine's passage result, including its conservative water and bed envelope. */
export function passageAssessments(result: SimulationResult): PassageAssessment[] {
  const nodes = new Map(result.nodes.map((node) => [node.nodeId, node]));
  return result.segments.flatMap((segment) => {
    const start = nodes.get(segment.startNodeId);
    const end = nodes.get(segment.endNodeId);
    return start && end ? [{ segment, from: start.distanceFromStartKm, to: end.distanceFromStartKm,
      startMinutes: start.cumulativeTravelTimeMinutes, endMinutes: end.cumulativeTravelTimeMinutes }] : [];
  });
}
