import assert from 'node:assert/strict';
import { before, after, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

let server;
let orderDepartureOptions;
let departureOptionCounts;
let DepartureOptionsTable;

before(async () => {
  server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, entries: [] },
    server: { middlewareMode: true, ws: false, watch: null } });
  ({ orderDepartureOptions, departureOptionCounts } = await server.ssrLoadModule('/src/services/departureOptions.ts'));
  ({ DepartureOptionsTable } = await server.ssrLoadModule('/src/components/DepartureOptionsTable.tsx'));
});
after(async () => { await server?.close(); });

const option = (hour, status, rank = null) => ({
  departure_at: `2026-11-30T${hour}:00:00Z`, eta_at: `2026-12-01T${hour}:00:00Z`,
  status, rank, feasible: ['feasible', 'caution'].includes(status), minimum_safety_margin_m: status === 'rejected' ? -.3 : .5,
  duration_minutes: 500, score: rank, bottleneck_name: 'Km 85–90', rejection_reason: status === 'rejected' ? 'Không đạt UKC' : null, checks: [],
});
const options = [option('12', 'feasible', 1), option('13', 'insufficient_data'), option('10', 'rejected'), option('11', 'caution', 2)];

test('all statuses remain in chronological order and the source result stays intact', () => {
  const original = options.map(row => row.departure_at);
  const ordered = orderDepartureOptions(options, 'time');
  assert.deepEqual(ordered.map(row => row.departure_at), [...original].sort());
  assert.deepEqual(options.map(row => row.departure_at), original);
  assert.equal(ordered.length, 4);
});

test('recommendation ordering retains rejected and missing-data options after every ranked proposal', () => {
  const ordered = orderDepartureOptions(options, 'recommendation');
  assert.deepEqual(ordered.map(row => row.rank), [1, 2, null, null]);
  assert.deepEqual(ordered.slice(2).map(row => row.status), ['rejected', 'insufficient_data']);
  assert.deepEqual(departureOptionCounts(options), { total: 4, recommended: 2, rejected: 1, incomplete: 1 });
});

test('the initial table renders all options, every recommendation rank and a simulation button on each row', () => {
  const result = { options, forecast_run_id: 'shared-forecast', comparison_departure_at: null };
  const html = renderToStaticMarkup(createElement(DepartureOptionsTable, { result, onReplay() {} }));
  const body = html.split('<tbody>')[1].split('</tbody>')[0];
  assert.equal((body.match(/<tr[ >]/g) ?? []).length, 4);
  assert.equal((body.match(/>Mô phỏng<\/button>/g) ?? []).length, 4);
  assert.match(body, /Ưu tiên #1/);
  assert.match(body, /Đề xuất #2/);
  assert.match(body, /Không đề xuất/);
  assert.match(body, /Chưa xếp hạng/);
  assert.match(html, /Hiển thị đủ 4 phương án/);
});

test('an entirely rejected search retains every alternative and labels its fallback as a hold reference', () => {
  const rejected = [option('10', 'rejected'), option('11', 'rejected')];
  const html = renderToStaticMarkup(createElement(DepartureOptionsTable, {
    result: { options: rejected, forecast_run_id: 'shared-forecast', comparison_departure_at: rejected[1].departure_at }, onReplay() {},
  }));
  assert.match(html, /Tham khảo khi hoãn/);
  assert.doesNotMatch(html, /Ưu tiên #1/);
  assert.equal((html.match(/>Mô phỏng<\/button>/g) ?? []).length, 2);
});
