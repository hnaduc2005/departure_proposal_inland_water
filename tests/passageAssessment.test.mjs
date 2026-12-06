import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createServer } from 'vite';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

let server;
let createLongitudinalModel;
let ChannelProfile;
const departure = Date.parse('2026-11-30T22:51:00+07:00');
const times = [0, 25, 50].map((minutes) => departure + minutes * 60_000);

before(async () => {
  server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, entries: [] },
    server: { middlewareMode: true, ws: false, watch: null } });
  ({ createLongitudinalModel } = await server.ssrLoadModule('/src/services/longitudinalSimulation.ts'));
  ({ ChannelProfile } = await server.ssrLoadModule('/src/components/simulation/ChannelProfile.tsx'));
  globalThis.window = { matchMedia: () => ({ matches: false }) };
});
after(async () => { delete globalThis.window; await server?.close(); });

function scenario(status = 'RESTRICTED', ukc = .0604) {
  const nodes = [0, 5, 10].map((km, index) => ({ id: `n${index}`, nodeId: `n${index}`,
    distanceFromStartKm: km, cumulativeTravelTimeMinutes: index * 25, channelBedElevationM: -15 }));
  const segment = (index) => ({ id: `s${index}`, startNodeId: `n${index}`, endNodeId: `n${index+1}`,
    status: index === 0 ? status : 'SAFE', ukcM: index === 0 ? ukc : 12,
    requiredUKCM: .3, assessmentWaterLevelM: .7723, channelBedElevationM: -1.9216,
    draftM: 2.5, squatM: .1335, reason: 'UKC đánh giá cả đoạn dưới ngưỡng.' });
  return { nodes, route: { nodes }, segments: [segment(0), segment(1)],
    totalDistanceKm: 10, totalTravelTimeMinutes: 50, configuration: { requiredUKC: .3 },
    departureTime: new Date(departure).toISOString(), vessel: { lengthM: 60, widthM: 10, draftM: 2.5 },
    forecastRun: { timestepMinutes: 25 }, playbackHydrology: {
      nodes: Object.fromEntries(nodes.map((n) => [n.id, times.map(() => [1.09, .77, 1.4])])) } };
}

test('a deep local reading does not hide a restricted passage or its assessment UKC', () => {
  const result = scenario();
  const original = JSON.stringify(result);
  const model = createLongitudinalModel(result, times);
  const reading = model.at(25);
  assert.ok(reading.ukc > 13); // Static clearance at the end of a segment is high.
  assert.equal(reading.ukcStatus, 'safe');
  assert.equal(reading.assessment.segment.status, 'RESTRICTED');
  assert.equal(reading.assessment.segment.ukcM, .0604); // Never recompute from local deep bed.
  const html = renderToStaticMarkup(createElement(ChannelProfile, { model, elapsed: 25, onSeek() {} }));
  assert.match(html, /UKC tĩnh tại tàu/);
  assert.match(html, /Đoạn hạn chế km 0.0–5.0/);
  assert.match(html, /1 đoạn hạn chế theo đánh giá hành trình/);
  assert.match(html, /UKC đánh giá 0.06 m \/ yêu cầu 0.30 m/);
  assert.doesNotMatch(html, /Chưa phát hiện đoạn dưới ngưỡng/);
  assert.equal(JSON.stringify(result), original);
});

test('the endpoint retains its incoming passage assessment and switches after departure', () => {
  const model = createLongitudinalModel(scenario(), times);
  assert.equal(model.at(25).assessment.segment.id, 's0');
  assert.equal(model.at(25.001).assessment.segment.id, 's1');
});

test('missing assessment data remains unknown even with a high static clearance', () => {
  const model = createLongitudinalModel(scenario('INSUFFICIENT_DATA', null), times);
  const html = renderToStaticMarkup(createElement(ChannelProfile, { model, elapsed: 25, onSeek() {} }));
  assert.match(html, /Chưa đủ dữ liệu/);
  assert.match(html, /UKC đánh giá — \/ yêu cầu 0.30 m/);
  assert.doesNotMatch(html, /Đoạn hạn chế km/);
  assert.doesNotMatch(html, /Không có đoạn hạn chế hoặc cảnh báo/);
});

test('safe passage results have no restricted overlay', () => {
  const model = createLongitudinalModel(scenario('SAFE', 1), times);
  const html = renderToStaticMarkup(createElement(ChannelProfile, { model, elapsed: 25, onSeek() {} }));
  assert.match(html, /Không có đoạn hạn chế hoặc cảnh báo theo đánh giá hành trình/);
  assert.doesNotMatch(html, /Đoạn hạn chế km/);
});
