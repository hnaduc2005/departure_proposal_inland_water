import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createServer } from 'vite';

const departure = Date.parse('2026-08-25T00:00:00Z');
const times = [0, 5, 10].map((minutes) => departure + minutes * 60_000);
const datum = 'fixture datum';
const bridge = {
  id: 'bridge', name: 'Fixture Bridge', source: 'Test geometry', datum,
  chainageKm: .348, deckLengthM: 2, spanWidthM: 30, soffitElevationM: 4, minimumAirGapM: .3,
};
const profile = { waterDatum: datum, bridges: [bridge], vesselHeight: { airDraftM: 3, source: 'Test vessel' }, bed: null };

let server;
let createLongitudinalModel;
let createRiverLayout;
let simulationStations;
let landmarksOnSimulationRoute;

before(async () => {
  server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, entries: [] },
    server: { middlewareMode: true, ws: false, watch: null } });
  ({ createLongitudinalModel } = await server.ssrLoadModule('/src/services/longitudinalSimulation.ts'));
  ({ createRiverLayout } = await server.ssrLoadModule('/src/components/simulation/geometry.ts'));
  ({ simulationStations, landmarksOnSimulationRoute } = await server.ssrLoadModule('/src/services/simulationScope.ts'));
});

after(async () => { await server?.close(); });

test('simulation shows only the active Chau Doc and Can Tho endpoint gauges', () => {
  const stations = ['tc', 'vn', 'ct', 'mt', 'cd'].map((id) => ({ id, active: true }));
  assert.deepEqual(simulationStations(stations).map(({ id }) => id), ['cd', 'ct']);
  assert.deepEqual(simulationStations(stations.map((s) => ({ ...s, active: s.id !== 'ct' }))).map(({ id }) => id), ['cd']);
});

test('corridor maxima remain constant over their cells and include a short shoal under the hull', () => {
  const result = fixture([-20, -20, -20], [2, 2, 2]);
  result.route.bathymetrySource = 'SURVEY_POINTS';
  result.route.surveyIntegration = { datumAligned: true };
  result.longitudinalProfile = { waterDatum: datum, bed: null, bridges: [], vesselHeight: null,
    sampledBed: { datum, matchingMethod: 'VESSEL_CORRIDOR_TIN', vesselWidthM: result.vessel.widthM,
      samples: [
        { chainageKm: 0, cellStartKm: 0, cellEndKm: .45, elevationM: -10, shallowestElevationM: -10 },
        { chainageKm: .5, cellStartKm: .45, cellEndKm: .55, elevationM: -10, shallowestElevationM: -1 },
        { chainageKm: 1, cellStartKm: .55, cellEndKm: 1, elevationM: -10, shallowestElevationM: -10 },
      ] } };
  const model = createLongitudinalModel(result, times);
  assert.equal(model.corridorMatched, true);
  assert.equal(model.highestBed(.46, .47), -1); // No dilution toward the neighboring -10 m sample.
  assert.equal(model.highestBed(.6, .7), -10);
});

test('custom vessel dimensions and height replace the saved vessel for playback', () => {
  const result = fixture([-20, -20, -20], [2, 2, 2]);
  result.vesselParameters = { lengthM: 75, widthM: 13, draftM: 2.7, speedKmh: 10, airDraftM: 4.2 };
  Object.assign(result.vessel, result.vesselParameters);
  let model = createLongitudinalModel(result, times);
  assert.equal(model.length, 75);
  assert.equal(model.beam, 13);
  assert.equal(model.draft, 2.7);
  assert.equal(model.height, 4.2);
  result.vessel.airDraftM = null;
  model = createLongitudinalModel(result, times);
  assert.equal(model.height, null); // Do not reuse the reference vessel's height.
});

test('landmarks stay near the simulated polyline and between its endpoints', () => {
  const route = { geometry: [[10, 105], [10.05, 105], [10.1, 105]] };
  const landmarks = [
    { name: 'along route', latitude: 10.05, longitude: 105.005 },
    { name: 'at destination', latitude: 10.1, longitude: 105 },
    { name: 'past destination', latitude: 10.105, longitude: 105 },
    { name: 'before origin', latitude: 9.995, longitude: 105 },
    { name: 'another river', latitude: 10.05, longitude: 105.08 },
    { name: 'invalid', latitude: NaN, longitude: 105 },
  ];
  assert.deepEqual(landmarksOnSimulationRoute(landmarks, route).map(({ name }) => name), ['along route', 'at destination']);
  assert.deepEqual(landmarksOnSimulationRoute(landmarks, { geometry: [] }), []);
});

test('selected survey keeps gaps and blocks all datum-dependent geometry until aligned', () => {
  const result = fixture([-20, -20, -20], [2, 2, 2]);
  result.route.bathymetrySource = 'SURVEY_POINTS';
  result.route.surveyIntegration = { datumAligned: false };
  result.longitudinalProfile = { waterDatum: 'UNVERIFIED', bed: null, bridges: [], sampledBed: {
    datum, samples: [0, .25, .5, .75, 1].map((chainageKm) => ({ chainageKm,
      elevationM: chainageKm === .5 ? null : -4, shallowestElevationM: chainageKm === .5 ? null : -3 })),
  } };
  let model = createLongitudinalModel(result, times);
  assert.equal(model.at(0).bedElevation, -4);
  assert.equal(model.at(0).rawStage, 2);
  assert.equal(model.at(0).stage, null);
  assert.equal(model.at(0).depth, null);
  assert.equal(model.at(0).ukc, null);
  assert.equal(model.at(5).bedElevation, null);
  assert.equal(model.bed(.4), null);
  assert.equal(model.bed(.25, 1), null); // No invented lateral cross section.
  assert.equal(model.firstContact(), null);
  result.route.surveyIntegration.datumAligned = true;
  result.longitudinalProfile.waterDatum = datum;
  model = createLongitudinalModel(result, times);
  assert.equal(model.at(0).depth, 6);
  assert.equal(model.at(0).ukc, 3); // Shallowest support, not the nearest -4 m sounding.
  assert.equal(model.at(5).ukc, null);
});

test('reference overview follows provided polyline vertices with no decorative bends', () => {
  const nodes = [
    { latitude: 10, longitude: 105, distanceFromStartKm: 0, channelBedElevationM: null, riverWidthScene: 7 },
    { latitude: 10, longitude: 105.1, distanceFromStartKm: 10, channelBedElevationM: null, riverWidthScene: 7 },
  ];
  const geometry = [[10, 105], [10.05, 105.02], [10, 105.1]];
  const layout = createRiverLayout(nodes, { geometry, geometryChainageKm: [0, 4, 10] });
  assert.ok(layout.point(.4).distanceTo(layout.project(...geometry[1])) < 1e-9);
  assert.ok(layout.point(.2).distanceTo(layout.project(...geometry[0]).lerp(layout.project(...geometry[1]), .5)) < 1e-9);
  assert.equal(layout.bed(.5), null);
});

test('reconstructed surface supports cross sections while preserving gaps and assessment inputs', () => {
  const result = fixture([-20, -20, -20], [2, 2, 2]);
  result.route.bathymetrySource = 'SURVEY_POINTS';
  result.route.surveyIntegration = { datumAligned: false };
  result.longitudinalProfile = { waterDatum: 'UNVERIFIED', bed: null, bridges: [], sampledBed: {
    datum, samples: [0, 1].map((chainageKm) => ({ chainageKm, elevationM: -4, shallowestElevationM: -3 })),
  }, reconstructedBed: {
    offsetsM: [-10, 0, 10], sections: [0, 1].map((chainageKm) => ({ chainageKm, elevationsM: [-1, -2, null] })),
  } };
  const model = createLongitudinalModel(result, times);
  assert.equal(model.surfaceBed(.5, -5), -1.5);
  assert.equal(model.surfaceBed(.5, 5), null);
  assert.equal(model.surfaceBed(.5, 11), null);
  assert.equal(model.bed(.5), -4);
  assert.equal(model.at(5).stage, null);
  assert.equal(model.at(5).ukc, null);
});

function fixture(beds, levels, infrastructure = null) {
  const nodes = beds.map((channelBedElevationM, index) => ({
    id: `node-${index}`, distanceFromStartKm: index * .5, channelBedElevationM,
    cumulativeTravelTimeMinutes: index * 5,
  }));
  return {
    nodes, route: { nodes }, segments: [{ requiredUKCM: .3 }, { requiredUKCM: .3 }], configuration: { requiredUKC: .3 },
    vessel: { lengthM: 60, widthM: 10, draftM: 2 }, totalDistanceKm: 1, totalTravelTimeMinutes: 10,
    departureTime: new Date(departure).toISOString(), forecastRun: { timestepMinutes: 5 }, longitudinalProfile: infrastructure,
    playbackHydrology: { nodes: Object.fromEntries(nodes.map(({ id }) => [id, levels.map((stage) => [stage, null, null])])) },
  };
}

test('gap completion preserves known shoals, marks assumptions and does not mutate survey inputs', () => {
  const result=fixture([-9,-9,-9],[0,0,0]);
  result.route.bathymetrySource='SURVEY_POINTS';
  result.route.surveyIntegration={datumAligned:true};
  const elevations=[null,-5,null,-1,null];
  const samples=elevations.map((elevationM,i)=>({chainageKm:i*.25,elevationM,shallowestElevationM:elevationM}));
  result.longitudinalProfile={waterDatum:datum,bed:null,bridges:[],sampledBed:{datum,samples}};
  const original=JSON.stringify(result);
  const model=createLongitudinalModel(result,times,{fillBedGaps:true});
  assert.equal(model.bed(0),-5);
  assert.equal(model.bed(.25),-5);
  assert.equal(model.bed(.5),-3);
  assert.equal(model.bed(.75),-1); // Known shallow point must not be smoothed away.
  assert.equal(model.bed(1),-1);
  assert.equal(model.bedSource(0),'edge_assumption');
  assert.equal(model.bedSource(.5),'interpolated_gap');
  assert.equal(model.bedSource(.75),'supported');
  assert.equal(model.bed(-.1),null);
  assert.equal(model.bed(1.1),null);
  assert.equal(model.at(5).assumedBed,true);
  assert.equal(model.at(7.5).ukcStatus,'danger');
  assert.equal(model.firstContact().kind,'grounding');
  assert.ok(model.firstContact().chainage<.75); // Bow reaches the shoal first.
  assert.equal(JSON.stringify(result),original);
  assert.equal(createLongitudinalModel(result,times).bed(.5),null);
  result.route.surveyIntegration.datumAligned=false;
  assert.equal(createLongitudinalModel(result,times,{fillBedGaps:true}).at(5).ukc,null);
});

test('gap completion cannot invent a bed when the source has no supported points', () => {
  const result=fixture([-9,-9,-9],[0,0,0]);
  result.route.bathymetrySource='SURVEY_POINTS';
  result.route.surveyIntegration={datumAligned:true};
  result.longitudinalProfile={waterDatum:datum,bed:null,bridges:[],sampledBed:{datum,
    samples:[0,.5,1].map(chainageKm=>({chainageKm,elevationM:null,shallowestElevationM:null}))}};
  const model=createLongitudinalModel(result,times,{fillBedGaps:true});
  assert.equal(model.bed(.5),null);
  assert.equal(model.at(5).depth,null);
  assert.equal(model.at(5).ukcStatus,'unknown');
  assert.equal(model.firstContact(),null);
});

test('warns below configured UKC and detects grounding at the bow before the center reaches the shoal', () => {
  const ground = createLongitudinalModel(fixture([-3, -1, -3], [0, 0, 0]), times);
  assert.ok(Math.abs(ground.at(0).ukc - .88) < 1e-9);
  assert.equal(ground.at(0).centerUkc, 1);
  assert.equal(ground.firstContact().kind, 'grounding');
  assert.ok(Math.abs(ground.firstContact().elapsed - 2.2) < .003);
  const shallow = createLongitudinalModel(fixture([-2.2, -2.2, -2.2], [0, 0, 0]), times);
  assert.equal(shallow.at(0).ukcStatus, 'warning');
  assert.equal(shallow.firstContact(), null);
});

test('sweeps the full passage of a narrow deck and uses the soffit for vertical separation', () => {
  const hit = createLongitudinalModel(fixture([-6, -6, -6], [1.5, 1.5, 1.5], profile), times);
  assert.equal(hit.firstContact().kind, 'bridge');
  assert.ok(Math.abs(hit.firstContact().elapsed - 3.17) < .003);
  assert.equal(hit.bridgePassage(bridge, 0, false).gap, -.5);
  assert.equal(hit.bridgePassage(bridge, 0, false).status, 'danger');
  const safe = createLongitudinalModel(fixture([-6, -6, -6], [.5, .5, .5], profile), times);
  assert.equal(safe.firstContact(), null);
  assert.equal(safe.bridgePassage(bridge, 0, false).status, 'safe');
});

test('reports unavailable vertical clearance and handles mismatched datums', () => {
  const unknown = createLongitudinalModel(fixture([-6, -6, -6], [null, null, null], profile), times);
  assert.equal(unknown.at(3.48).ukc, null);
  assert.equal(unknown.firstContact(), null);
  const mismatch = createLongitudinalModel(fixture([-6, -6, -6], [1.5, 1.5, 1.5], { ...profile, waterDatum: 'other datum' }), times);
  assert.deepEqual(mismatch.bridges, []);
  assert.equal(mismatch.firstContact(), null);
});

test('checks the complete beam against surveyed bottom and bridge span', () => {
  const surveyed = { ...profile, bridges: [], bed: {
    datum, sections: [0, 1].map((chainageKm) => ({ chainageKm, points: [[-16, -4], [-4, -1], [0, -4], [16, -4]] })),
  } };
  const shoal = createLongitudinalModel(fixture([-6, -6, -6], [0, 0, 0], surveyed), times);
  assert.equal(shoal.at(0).centerUkc, 2);
  assert.equal(shoal.at(0).ukc, -1);
  assert.equal(shoal.firstContact().elapsed, 0);
  const span = { ...profile, bridges: [{ ...bridge, spanWidthM: 8 }] };
  const tooWide = createLongitudinalModel(fixture([-6, -6, -6], [null, null, null], span), []);
  assert.equal(tooWide.firstContact().sideImpact, true);
  assert.ok(Math.abs(tooWide.firstContact().elapsed - 3.17) < .003);
});
