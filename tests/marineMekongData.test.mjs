import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { gzipSync } from 'node:zlib';
import { readFileSync, existsSync } from 'node:fs';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

let server;
let lib;
let reader;

before(async () => {
  server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, entries: [] },
    server: { middlewareMode: true, ws: false, watch: null } });
  lib = await server.ssrLoadModule('/src/services/marineMekongData.ts');
  reader = await server.ssrLoadModule('/src/components/MarineMekongDataReader.tsx');
});
after(async () => { await server?.close(); });

test('file kinds are detected by extension only', () => {
  assert.equal(lib.detectKind('a.CSV'), 'csv');
  assert.equal(lib.detectKind('current2026120817.dat'), 'dat');
  assert.equal(lib.detectKind('delft_20251209.nc'), 'nc');
  assert.equal(lib.detectKind('x.xlsx'), null);
});

test('normalized CSV is summarized for route points only', () => {
  const row = (time, name, route, along) => ({ time_utc: time, point_name: name, route_id: route, distance_to_route_km: '0.3',
    u_east_ms: '0.1', v_north_ms: '0.1', along_route_ms: along, source: 'ICOE-MARINEMEKONG model forecast', data_type: 'model_forecast' });
  const rows = [row('2026-12-08T00:00:00Z', 'Châu Đốc', 'r1', '0.1'), row('2026-12-08T01:00:00Z', 'Châu Đốc', 'r1', '0.3'),
    row('2026-12-08T00:00:00Z', 'Mỹ Tho', '', '')];
  const summary = lib.summarizeImportCsv(rows, 'x.csv');
  assert.equal(summary.points.length, 1);
  assert.equal(summary.points[0].name, 'Châu Đốc');
  assert.ok(Math.abs(summary.points[0].mean - 0.2) < 1e-9);
  assert.throws(() => lib.summarizeImportCsv([{ a: '1' }], 'bad.csv'), /Thiếu cột/);
});

test('marinemekong .dat (prefix + base64 + gzip JSON) decodes and samples the nearest wet cell', async () => {
  const header = { parameterCategory: 2, refTime: '2026-12-08T17:00:00.000Z', lo1: 105.0, la1: 10.8, dx: 0.01, dy: 0.01, nx: 100, ny: 100 };
  const u = new Array(100 * 100).fill(0), v = new Array(100 * 100).fill(0);
  const j = Math.round((10.8 - 10.70528) / 0.01), i = Math.round((105.1314 - 105.0) / 0.01);
  u[j * 100 + i] = 0.3; v[j * 100 + i] = 0.4;
  const body = gzipSync(Buffer.from(JSON.stringify([{ header: { ...header, parameterNumber: 2 }, data: u }, { header: { ...header, parameterNumber: 3 }, data: v }])));
  const text = 'c' + body.toString('base64');
  const records = await lib.decodeMarineDat(text);
  assert.equal(records.length, 2);
  const summary = lib.summarizeDat(records, 'current2026120817.dat');
  assert.match(summary.title, /Dòng chảy/);
  const chauDoc = summary.points.find(p => p.name === 'Châu Đốc');
  assert.ok(Math.abs(chauDoc.max - 0.5) < 1e-9);
  await assert.rejects(() => lib.decodeMarineDat('c!!!not-base64'), /base64/);
});

test('header button picks files and the result card states that files feed no calculation', () => {
  const button = renderToStaticMarkup(createElement(reader.MarineMekongPickButton, { onPick: () => {}, reading: false }));
  assert.match(button, /accept=".csv,.dat,.nc"/);
  assert.match(button, /Đọc dữ liệu marinemekong/);
  const empty = { summary: null, reading: false, error: '', fileName: '' };
  assert.equal(renderToStaticMarkup(createElement(reader.MarineMekongResultCard, { state: empty, onClose: () => {} })), '');
  const html = renderToStaticMarkup(createElement(reader.MarineMekongResultCard, { state: { ...empty, error: 'x', fileName: 'a.nc' }, onClose: () => {} }));
  assert.match(html, /không dùng trong dự báo, mô phỏng hay xếp hạng đề xuất/);
});

const delftFile = process.env.DELFT_TEST_FILE;
test('Delft3D NetCDF summary reads water level and speed at route points', { skip: !delftFile || !existsSync(delftFile) }, async () => {
  const h5 = (await import('h5wasm/node')).default;
  const buffer = readFileSync(delftFile);
  const summary = await lib.summarizeDelft(buffer.buffer.slice(buffer.byteOffset, buffer.byteOffset + buffer.byteLength), 'delft.nc', h5);
  assert.equal(summary.kind, 'nc');
  const levels = summary.points.filter(p => p.label === 'Mực nước mô hình');
  assert.equal(levels.length, 3);
  for (const p of levels) { assert.equal(p.rows, 24); assert.ok(p.distanceKm < 1); assert.ok(p.min < p.max); }
});
