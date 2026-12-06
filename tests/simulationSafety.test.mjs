import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createServer } from 'vite';

let server;
let firstSimulationStop, playbackLimit, advancePlayback, simulationStopDescription, createLongitudinalModel;
before(async () => {
  server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, entries: [] },
    server: { middlewareMode: true, ws: false, watch: null } });
  ({ firstSimulationStop, playbackLimit, advancePlayback, simulationStopDescription } = await server.ssrLoadModule('/src/services/simulationSafety.ts'));
  ({ createLongitudinalModel } = await server.ssrLoadModule('/src/services/longitudinalSimulation.ts'));
});
after(async () => { await server?.close(); });

function scenario(ukc = .06, status = 'RESTRICTED') {
  return { nodes: [0, 85, 90].map((km, i) => ({ nodeId: `n${i}`, distanceFromStartKm: km,
    cumulativeTravelTimeMinutes: km * 5 })), segments: [
    { id: 'safe', startNodeId: 'n0', endNodeId: 'n1', status: 'SAFE', ukcM: 5, requiredUKCM: .3 },
    { id: 'shallow', startNodeId: 'n1', endNodeId: 'n2', status, ukcM: ukc, requiredUKCM: .3 },
  ] };
}

test('a restricted positive UKC stops playback before the segment without claiming a collision', () => {
  const result = scenario();
  const original = JSON.stringify(result);
  const stop = firstSimulationStop(result, null);
  assert.equal(stop.kind, 'ukc');
  assert.equal(stop.chainage, 85);
  assert.equal(stop.elapsed, 425);
  assert.match(simulationStopDescription(stop), /UKC đánh giá 0.06 m < yêu cầu 0.30 m/);
  assert.doesNotMatch(simulationStopDescription(stop), /chạm đáy/);
  assert.equal(JSON.stringify(result), original);
});

test('the earliest physical collision or unsafe passage determines the same stop for every view', () => {
  const contact = { kind: 'grounding', elapsed: 400, chainage: 80 };
  assert.equal(firstSimulationStop(scenario(), contact), contact);
  assert.equal(firstSimulationStop(scenario(), { ...contact, elapsed: 430 }).kind, 'ukc');
  assert.equal(firstSimulationStop(scenario(2, 'SAFE'), contact), contact);
  assert.equal(firstSimulationStop(scenario(null, 'INSUFFICIENT_DATA'), null), null);
  assert.equal(firstSimulationStop(scenario(.3, 'SAFE'), null), null);
});

test('playback cannot jump over the stop at any supported speed or after a delayed frame', () => {
  for (const speed of [.25, .5, 1, 2, 5, 10]) {
    const limit = playbackLimit(554.53, 425);
    let elapsed = 424.999;
    for (let frame = 0; frame < 10; frame++) {
      elapsed = advancePlayback(elapsed, frame === 0 ? 10 : 1 / 60, speed, limit);
      assert.equal(elapsed, 425);
    }
  }
  assert.equal(advancePlayback(0, .25, 10, playbackLimit(500, 0)), 0);
  assert.equal(advancePlayback(425, .25, 10, playbackLimit(554.53, null)), 435); // Explicit opt-out permits viewing beyond it.
});

test('a failed bridge clearance stops before the bow enters and competes with other hazards', () => {
  const check = { name: 'Cầu Châu Đốc', status: 'RESTRICTED', stopChainageKm: .87, stopElapsedMinutes: 4.35,
    reason: 'Dự trữ hở đỉnh âm.' };
  const result = { ...scenario(), configuration: { checkBridges: true }, bridgeChecks: [check] };
  const stop = firstSimulationStop(result, { kind: 'bridge', elapsed: 4.56, chainage: .912 });
  assert.equal(stop.kind, 'bridge-clearance');
  assert.equal(stop.elapsed, 4.35);
  assert.match(simulationStopDescription(stop), /Dừng trước Cầu Châu Đốc tại km 0.870/);
  assert.equal(firstSimulationStop(result, { kind: 'grounding', elapsed: 3, chainage: .6 }).kind, 'grounding');
  assert.equal(firstSimulationStop({ ...result, configuration: { checkBridges: false } }, null).kind, 'ukc');
  assert.equal(firstSimulationStop({ ...result, bridgeChecks: [{ ...check, status: 'INSUFFICIENT_DATA' }] }, null).kind, 'ukc');
});

test('the bow stops on a narrow corridor cell boundary before its center reaches the shoal', () => {
  const departure = Date.parse('2026-11-30T00:00:00Z');
  const times = [departure, departure + 600_000];
  const nodes = [0, 1].map((km, i) => ({ id: `n${i}`, nodeId: `n${i}`, distanceFromStartKm: km,
    cumulativeTravelTimeMinutes: i * 10, channelBedElevationM: -10 }));
  const result = { nodes, route: { nodes, bathymetrySource: 'SURVEY_POINTS', surveyIntegration: { datumAligned: true } },
    departureTime: new Date(departure).toISOString(), totalTravelTimeMinutes: 10, totalDistanceKm: 1,
    vessel: { lengthM: 1, widthM: 1, draftM: 2 }, segments: [], configuration: { requiredUKC: .3 },
    forecastRun: { timestepMinutes: 10 }, playbackHydrology: { nodes: { n0: [[0, 0, 0], [0, 0, 0]], n1: [[0, 0, 0], [0, 0, 0]] } },
    longitudinalProfile: { waterDatum: 'test', bed: null, bridges: [], sampledBed: { datum: 'test', matchingMethod: 'VESSEL_CORRIDOR_TIN', samples: [
      { chainageKm: 0, cellStartKm: 0, cellEndKm: .100004, elevationM: -10, shallowestElevationM: -10 },
      { chainageKm: .100009, cellStartKm: .100004, cellEndKm: .100014, elevationM: -1, shallowestElevationM: -1 },
      { chainageKm: 1, cellStartKm: .100014, cellEndKm: 1, elevationM: -10, shallowestElevationM: -10 },
    ] } } };
  const model = createLongitudinalModel(result, times);
  const contact = model.firstContact();
  assert.equal(contact.kind, 'grounding');
  assert.ok(Math.abs(contact.chainage - (.100004 - .0005)) < 1e-7);
  assert.equal(model.at(contact.elapsed).contact.kind, 'grounding');
});
