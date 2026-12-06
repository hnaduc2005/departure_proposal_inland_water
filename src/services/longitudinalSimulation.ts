import type { NavigationBridge, SimulationResult, SurveySection } from '../types/simulation';
import { interpolateLevel, sampleForecast } from './playbackHydrology';
import { passageAssessments } from './passageAssessment';

function interpolateAt<T>(rows: T[], value: number, coordinate: (row: T) => number, read: (row: T) => number | null): number | null {
  if (!rows.length || value < coordinate(rows[0]) || value > coordinate(rows[rows.length - 1])) return null;
  let left = 0;
  let right = rows.length - 1;
  while (right - left > 1) {
    const mid = (left + right) >>> 1;
    if (coordinate(rows[mid]) <= value) left = mid;
    else right = mid;
  }
  if (value === coordinate(rows[left])) return read(rows[left]);
  if (value === coordinate(rows[right])) return read(rows[right]);
  const fraction = (value - coordinate(rows[left])) / (coordinate(rows[right]) - coordinate(rows[left]));
  return interpolateLevel(read(rows[left]), read(rows[right]), fraction);
}

function validPositive(value: number | null | undefined): number | null {
  return value != null && Number.isFinite(value) && value > 0 ? value : null;
}

export type Contact = { kind: 'grounding' | 'bridge'; elapsed: number; chainage: number; bridge?: NavigationBridge; sideImpact?: boolean; assumedBed?: boolean };
type ClearanceStatus = 'unknown' | 'danger' | 'warning' | 'safe';

export function createLongitudinalModel(result: SimulationResult, times: number[], options: { fillBedGaps?: boolean } = {}) {
  const { nodes, route, vessel, longitudinalProfile: profile } = result;
  const departureMs = Date.parse(result.departureTime);
  const routeLength = result.totalDistanceKm;
  const duration = result.totalTravelTimeMinutes;
  const passages = passageAssessments(result);
  const matchingBed = profile?.bed && profile.bed.datum === profile.waterDatum ? profile.bed : null;
  const sections = matchingBed?.sections ?? [];
  const reconstruction = profile?.reconstructedBed ?? null;
  const surfaceOffsets = reconstruction?.offsetsM ?? [];
  const surfaceRows = reconstruction?.sections ?? [];
  const measuredSurfaceBed = (km: number, offset = 0) => interpolateAt(surfaceRows, km, (row) => row.chainageKm,
    (row) => interpolateAt(surfaceOffsets, offset, (x) => x, (x) => row.elevationsM[surfaceOffsets.indexOf(x)] ?? null));
  const sampledBed = profile?.sampledBed;
  const samples = sampledBed?.samples ?? [];
  const corridorMatched = sampledBed?.matchingMethod === 'VESSEL_CORRIDOR_TIN';
  const sampled = route.bathymetrySource === 'SURVEY_POINTS' || !!sampledBed;
  // Match the simulation engine's gap interpolation. Keep measured inputs and
  // their shallowest elevations intact so the cutaway can show their provenance.
  const fillBedGaps = options.fillBedGaps === true && sampled;
  const supportedSamples = samples.filter((s) => s.elevationM !== null && Number.isFinite(s.elevationM));
  function completedValue(km: number, shallow = false): number | null {
    if (supportedSamples.length < (corridorMatched ? 2 : 1) || km < 0 || km > routeLength) return null;
    const bounded = Math.max(supportedSamples[0].chainageKm, Math.min(supportedSamples.at(-1)!.chainageKm, km));
    return interpolateAt(supportedSamples, bounded, (s) => s.chainageKm,
      (s) => shallow ? s.shallowestElevationM ?? s.elevationM : s.elevationM);
  }
  const missingBedIntervals = samples.slice(0, -1).flatMap((s, i) => s.elevationM === null || samples[i+1].elevationM === null
    ? [{ from: s.chainageKm, to: samples[i+1].chainageKm }] : []);
  const datumAligned = sampled ? route.surveyIntegration?.datumAligned === true && sampledBed?.datum === profile?.waterDatum : true;
  const bridges = (profile?.bridges ?? []).filter((bridge) => bridge.datum === profile?.waterDatum).sort((a, b) => a.chainageKm - b.chainageKm);
  const collisionBridges = bridges.filter(bridge => !bridge.assumed || result.configuration?.checkBridges === true);
  const length = validPositive(vessel.lengthM);
  const beam = validPositive(vessel.widthM);
  const draft = validPositive(vessel.draftM);
  const height = result.vesselParameters ? validPositive(vessel.airDraftM) : validPositive(profile?.vesselHeight?.airDraftM);
  const halfHull = (length ?? 0) / 2000;
  const hasHull = length !== null && beam !== null && draft !== null;
  const routeBed = (km: number) => interpolateAt(route.nodes, km, (node) => node.distanceFromStartKm,
    (node) => Number.isFinite(node.channelBedElevationM) ? node.channelBedElevationM : null);
  const sectionValue = (section: SurveySection, offset: number) => interpolateAt(section.points, offset, ([x]) => x, ([, y]) => y);
  const surveyedBedAt = (km: number, offset: number) => interpolateAt(sections, km, (section) => section.chainageKm,
    (section) => sectionValue(section, offset));
  const observedBed = (km: number, offset = 0) => sampled
    ? (offset === 0 ? interpolateAt(samples, km, (s) => s.chainageKm, (s) => s.elevationM) : null)
    : matchingBed ? surveyedBedAt(km, offset) : routeBed(km);
  const bed = (km: number, offset = 0) => fillBedGaps ? completedValue(km) : observedBed(km, offset);
  const bedSource = (km: number) => observedBed(km) !== null ? 'supported' as const
    : !fillBedGaps || completedValue(km) === null ? 'missing' as const
    : km < supportedSamples[0].chainageKm || km > supportedSamples.at(-1)!.chainageKm ? 'edge_assumption' as const : 'interpolated_gap' as const;
  // The moving longitudinal cut extrudes its centerline across the beam so
  // visible keel clearance agrees with the 1D scenario. Transverse terrain is
  // still shown separately in the bounded survey view, without filling land.
  const surfaceBed = (km: number, offset = 0) => fillBedGaps ? bed(km) : measuredSurfaceBed(km, offset);
  const bedKnots = sampled ? samples.map((s) => s.chainageKm) : matchingBed ? sections.map((section) => section.chainageKm) : route.nodes.map((node) => node.distanceFromStartKm);
  const surveyOffsets = [...new Set(sections.flatMap((section) => section.points.map(([offset]) => offset)))].sort((a, b) => a - b);
  const minOffset = sections.length ? Math.max(...sections.map((row) => row.points[0][0])) : -46;
  const maxOffset = sections.length ? Math.min(...sections.map((row) => row.points[row.points.length - 1][0])) : 46;
  const chainageAt = (elapsed: number) => interpolateAt(nodes, elapsed, (node) => node.cumulativeTravelTimeMinutes,
    (node) => node.distanceFromStartKm) ?? (elapsed <= 0 ? 0 : routeLength);
  const elapsedAt = (km: number) => interpolateAt(nodes, km, (node) => node.distanceFromStartKm, (node) => node.cumulativeTravelTimeMinutes);
  const rawWater = (km: number, elapsed: number) => interpolateAt(route.nodes, km, (node) => node.distanceFromStartKm, (node) => sampleForecast(
    times, result.playbackHydrology?.nodes[node.id], departureMs + elapsed * 60_000, result.forecastRun.timestepMinutes,
  )[0]);
  const water = (km: number, elapsed: number) => datumAligned ? rawWater(km, elapsed) : null;

  const sectionMaxima = new Map<number, number | null>();

  function highestAt(km: number): number | null {
    if (sampled) return fillBedGaps ? completedValue(km, true)
      : interpolateAt(samples, km, (s) => s.chainageKm, (s) => s.shallowestElevationM);
    if (!matchingBed || beam === null) return bed(km);
    if (sectionMaxima.has(km)) return sectionMaxima.get(km) ?? null;
    const next = sections.findIndex((row) => row.chainageKm >= km);
    if (next < 0) return null;
    const exact = sections[next]?.chainageKm === km;
    const rows = exact ? [sections[next]] : sections.slice(next - 1, next + 1);
    const offsets = new Set([-beam / 2, beam / 2]);
    for (const row of rows) for (const [offset] of row.points) if (Math.abs(offset) < beam / 2) offsets.add(offset);
    let max = -Infinity;
    for (const offset of offsets) {
      const level = bed(km, offset);
      if (level === null) { if (exact) sectionMaxima.set(km, null); return null; }
      max = Math.max(max, level);
    }
    if (exact) sectionMaxima.set(km, max);
    return max;
  }

  function highestBed(from: number, to: number): number | null {
    // Footprint is clipped to the modeled route, with no extension of the bed past either end.
    const left = Math.max(0, from);
    const right = Math.min(routeLength, to);
    if (corridorMatched) {
      let lo = 0, hi = samples.length;
      while (lo < hi) {
        const mid = (lo + hi) >>> 1;
        if ((samples[mid].cellEndKm ?? samples[mid].chainageKm) < left - 1e-8) lo = mid + 1;
        else hi = mid;
      }
      let highest = -Infinity;
      for (let index = lo; index < samples.length; index++) {
        const sample = samples[index];
        if ((sample.cellStartKm ?? sample.chainageKm) > right + 1e-8) break;
        const level = fillBedGaps ? completedValue(sample.chainageKm, true) : sample.shallowestElevationM;
        if (level === null) return null;
        highest = Math.max(highest, level);
      }
      return Number.isFinite(highest) ? highest : null;
    }
    let highest = -Infinity;
    for (const km of [left, ...bedKnots.filter((knot) => knot > left && knot < right), right]) {
      const level = highestAt(km);
      if (level === null) return null;
      highest = Math.max(highest, level);
    }
    return Number.isFinite(highest) ? highest : null;
  }

  function overlaps(bridge: NavigationBridge, left: number, right = left) {
    const halfDeck = bridge.deckLengthM / 2000;
    return left - halfHull <= bridge.chainageKm + halfDeck + 1e-9 && right + halfHull >= bridge.chainageKm - halfDeck - 1e-9;
  }
  const narrowSpan = (bridge: NavigationBridge) => beam !== null && beam >= bridge.spanWidthM;

  function at(elapsed: number) {
    const chainage = chainageAt(elapsed);
    const stage = water(chainage, elapsed);
    const bedElevation = bed(chainage);
    const depth = stage === null || bedElevation === null ? null : stage - bedElevation;
    const keel = stage === null || draft === null ? null : stage - draft;
    const footprintBed = hasHull ? highestBed(chainage - halfHull, chainage + halfHull) : null;
    const ukc = keel === null || footprintBed === null ? null : keel - footprintBed;
    const assessment = passages.find((passage) => elapsed <= passage.endMinutes) ?? passages.at(-1);
    const segment = assessment?.segment ?? result.segments.at(-1);
    const requiredUKC = segment?.requiredUKCM ?? result.configuration.requiredUKC;
    const roof = stage !== null && height !== null ? stage + height : null;
    const crossing = bridges.filter((bridge) => overlaps(bridge, chainage));
    const bridge = collisionBridges.find((item) => crossing.includes(item)
      && (narrowSpan(item) || (roof !== null && roof >= item.soffitElevationM)));
    const assumedBed = fillBedGaps && (bedSource(chainage) !== 'supported' || missingBedIntervals.some((gap) =>
      gap.from < chainage + halfHull && gap.to > chainage - halfHull));
    const contact: Contact | null = ukc !== null && ukc <= 0 ? { kind: 'grounding', elapsed, chainage, assumedBed }
      : bridge && hasHull ? { kind: 'bridge', elapsed, chainage, bridge, sideImpact: narrowSpan(bridge) } : null;
    const ukcStatus: ClearanceStatus = ukc === null ? 'unknown' : ukc <= 0 ? 'danger' : ukc < requiredUKC ? 'warning' : 'safe';
    return { chainage, stage, rawStage: rawWater(chainage, elapsed), bedElevation, depth, keel, ukc, requiredUKC, ukcStatus, centerUkc: depth !== null && draft !== null ? depth - draft : null,
      footprintBed, roof, crossing, contact, assumedBed, bedSource: bedSource(chainage), assessment };
  }

  function bridgePassage(bridge: NavigationBridge, viewElapsed: number, crossing: boolean) {
    const arrival = elapsedAt(bridge.chainageKm);
    const atTime = crossing ? viewElapsed : arrival;
    const stage = atTime === null ? null : water(crossing ? chainageAt(atTime) : bridge.chainageKm, atTime);
    const available = stage === null ? null : bridge.soffitElevationM - stage;
    const gap = available === null || height === null ? null : available - height;
    const sideImpact = narrowSpan(bridge);
    return { bridge, arrival, stage, available, gap, sideImpact,
      status: sideImpact ? 'danger' : gap === null ? 'unknown' : gap <= 0 ? 'danger' : bridge.minimumAirGapM === null ? 'unknown'
        : gap < bridge.minimumAirGapM ? 'warning' : 'safe' } as const;
  }

  function firstContact(): Contact | null {
    if (!hasHull || draft === null || !(duration > 0) || (!times.length && !collisionBridges.some(narrowSpan))) return null;
    const draftM = draft;
    const breaks = new Set([0, duration]);
    const add = (value: number | null) => { if (value !== null && value > 0 && value < duration) breaks.add(value); };
    for (const time of times) add((time - departureMs) / 60_000);
    for (const row of nodes) add(row.cumulativeTravelTimeMinutes);
    for (const knot of bedKnots) { add(elapsedAt(knot - halfHull)); add(elapsedAt(knot + halfHull)); }
    if (corridorMatched) for (const sample of samples) {
      for (const edge of [sample.cellStartKm, sample.cellEndKm]) if (edge != null) {
        add(elapsedAt(edge - halfHull)); add(elapsedAt(edge + halfHull));
      }
    }
    for (const bridge of collisionBridges) {
      const approach = halfHull + bridge.deckLengthM / 2000;
      add(elapsedAt(bridge.chainageKm - approach));
      add(elapsedAt(bridge.chainageKm + approach));
    }
    const ordered = [...breaks].sort((a, b) => a - b);

    function search(start: number, end: number): Contact | null {
      const left = at(start);
      if (left.contact) return left.contact;
      const right = at(end);
      const middle = at((start + end) / 2);
      if (left.stage === null || right.stage === null || middle.stage === null) return middle.contact ?? right.contact;

      // With chainage and time at their interpolation knots, water along the moving path is quadratic.
      const quadratic = 2 * (left.stage + right.stage - 2 * middle.stage);
      const linear = right.stage - left.stage - quadratic;
      const turning = -linear / (2 * quadratic);
      const extreme = turning > 0 && turning < 1 ? left.stage + linear * turning + quadratic * turning * turning : middle.stage;
      const minStage = Math.min(left.stage, right.stage, extreme);
      const maxStage = Math.max(left.stage, right.stage, extreme);
      const maxBed = highestBed(left.chainage - halfHull, right.chainage + halfHull);
      const couldGround = maxBed !== null && minStage - draftM <= maxBed;
      const couldHitBridge = collisionBridges.some((bridge) => overlaps(bridge, left.chainage, right.chainage)
        && (narrowSpan(bridge) || (height !== null && maxStage + height >= bridge.soffitElevationM)));
      if (!couldGround && !couldHitBridge) return null;
      if (end - start <= 1 / 600) return middle.contact ?? right.contact;
      const split = (start + end) / 2;
      return search(start, split) ?? search(split, end);
    }

    for (let i = 1; i < ordered.length; i += 1) {
      const collision = search(ordered[i - 1], ordered[i]);
      if (collision) return collision;
    }
    return null;
  }

  return { at, bed, bedKnots, water, elapsedAt, bridges, bridgePassage, firstContact, departureMs, duration, routeLength,
    hasHull, length, beam, draft, height, halfHull, minOffset, maxOffset, surveyOffsets, surveyed: matchingBed !== null, corridorMatched,
    sampled, datumAligned, reconstruction, surfaceBed, measuredSurfaceBed, surfaceOffsets, fillBedGaps, bedSource, observedBed,
    missingBedIntervals, supportedBedCount: supportedSamples.length, totalBedCount: samples.length,
    highestBed, passages,
    mismatchedDatum: (profile?.bridges.length ?? 0) > bridges.length || Boolean(profile?.bed && !matchingBed) };
}

export type LongitudinalModel = ReturnType<typeof createLongitudinalModel>;
