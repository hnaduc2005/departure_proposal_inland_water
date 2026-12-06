import type { Contact } from './longitudinalSimulation';
import { passageAssessments, type PassageAssessment } from './passageAssessment';
import type { BridgeCheck, SimulationResult } from '../types/simulation';

export type SimulationStop = Contact | {
  kind: 'ukc'; elapsed: number; chainage: number; passage: PassageAssessment;
} | {
  kind: 'bridge-clearance'; elapsed: number; chainage: number; check: BridgeCheck;
};

/** Stop at the entrance to an unsafe passage; its envelope is not a local collision. */
export function firstSimulationStop(result: SimulationResult, contact: Contact | null): SimulationStop | null {
  const passage = passageAssessments(result).find(({ segment }) => segment.status === 'RESTRICTED'
    && segment.ukcM !== null && Number.isFinite(segment.ukcM) && segment.ukcM < segment.requiredUKCM);
  let first: SimulationStop | null = contact;
  if (passage && (!first || passage.startMinutes < first.elapsed)) {
    first = { kind: 'ukc', elapsed: passage.startMinutes, chainage: passage.from, passage };
  }
  for (const check of result.configuration?.checkBridges ? result.bridgeChecks ?? [] : []) {
    if (check.status === 'RESTRICTED' && Number.isFinite(check.stopElapsedMinutes)
      && (!first || check.stopElapsedMinutes < first.elapsed)) {
      first = { kind: 'bridge-clearance', elapsed: check.stopElapsedMinutes, chainage: check.stopChainageKm, check };
    }
  }
  return first;
}

export function simulationStopDescription(stop: SimulationStop): string {
  if (stop.kind === 'ukc') {
    const { segment, from, to } = stop.passage;
    return `Dừng trước đoạn km ${from.toFixed(2)}–${to.toFixed(2)}: UKC đánh giá ${segment.ukcM!.toFixed(2)} m < yêu cầu ${segment.requiredUKCM.toFixed(2)} m.`;
  }
  if (stop.kind === 'bridge-clearance') {
    return `Dừng trước ${stop.check.name} tại km ${stop.chainage.toFixed(3)}. ${stop.check.reason}`;
  }
  return stop.kind === 'grounding' ? `Dừng khi chạm đáy tại km ${stop.chainage.toFixed(3)}.`
    : `Dừng tại nguy cơ va cầu ${stop.bridge?.name ?? ''}, km ${stop.chainage.toFixed(3)}.`;
}

export function playbackLimit(totalMinutes: number, stopAtMinutes: number | null): number {
  return Math.max(0, Math.min(totalMinutes, stopAtMinutes ?? totalMinutes));
}

/** Clamp every frame, including one that would jump past a short hazard at 10x. */
export function advancePlayback(elapsed: number, deltaSeconds: number, speed: number, limit: number): number {
  return Math.min(limit, elapsed + Math.max(0, Math.min(deltaSeconds, .25)) * 4 * speed);
}
