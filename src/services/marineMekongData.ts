/**
 * Read-only parsers for files downloaded from marinemekong.com.
 *
 * Everything here runs in the browser on a file the user picks. Nothing is sent to
 * the backend, stored, or used by forecasts, simulation or departure ranking.
 */

export type MarineFileKind = 'csv' | 'dat' | 'nc';

export interface RoutePoint { id: string; name: string; latitude: number; longitude: number }

// Gauges on route r1 plus Long Xuyên (km ~56), the interior point without a gauge.
export const ROUTE_POINTS: RoutePoint[] = [
  { id: 'cd', name: 'Châu Đốc', latitude: 10.70528, longitude: 105.1314 },
  { id: 'lx', name: 'Long Xuyên', latitude: 10.386, longitude: 105.444 },
  { id: 'ct', name: 'Cần Thơ', latitude: 10.052889, longitude: 105.786 },
];

export interface PointStat {
  name: string;
  distanceKm: number | null;
  rows: number;
  min: number | null;
  mean: number | null;
  max: number | null;
  unit: string;
  label: string;
}

export interface MarineSummary {
  kind: MarineFileKind;
  fileName: string;
  title: string;
  facts: { label: string; value: string }[];
  points: PointStat[];
  warnings: string[];
}

export function detectKind(fileName: string): MarineFileKind | null {
  const lower = fileName.toLowerCase();
  if (lower.endsWith('.csv')) return 'csv';
  if (lower.endsWith('.dat')) return 'dat';
  if (lower.endsWith('.nc')) return 'nc';
  return null;
}

export function distanceKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const rad = Math.PI / 180;
  const dLat = (lat2 - lat1) * rad;
  const dLon = (lon2 - lon1) * rad;
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLon / 2) ** 2;
  return 6371.0088 * 2 * Math.asin(Math.min(1, Math.sqrt(a)));
}

function stats(values: number[]): { min: number | null; mean: number | null; max: number | null } {
  const finite = values.filter(Number.isFinite);
  if (!finite.length) return { min: null, mean: null, max: null };
  let min = Infinity, max = -Infinity, sum = 0;
  for (const v of finite) { if (v < min) min = v; if (v > max) max = v; sum += v; }
  return { min, mean: sum / finite.length, max };
}

const fmtTime = (ms: number) => new Date(ms).toISOString().replace('T', ' ').slice(0, 16) + ' UTC';

// ---------------------------------------------------------------- CSV (import format)

/** CSV rows in the DongChay_import_r1 format: time_utc, point_name, lat, lon, u/v/along_route_ms, source... */
export function summarizeImportCsv(rows: Record<string, string>[], fileName: string): MarineSummary {
  const required = ['time_utc', 'point_name', 'u_east_ms', 'v_north_ms'];
  const header = rows.length ? Object.keys(rows[0]) : [];
  const missing = required.filter(column => !header.includes(column));
  if (missing.length) throw new Error(`Thiếu cột bắt buộc: ${missing.join(', ')}`);
  const times = rows.map(row => Date.parse(row.time_utc)).filter(Number.isFinite);
  const byPoint = new Map<string, Record<string, string>[]>();
  for (const row of rows) byPoint.set(row.point_name, [...(byPoint.get(row.point_name) ?? []), row]);
  const onRoute = [...byPoint.entries()].filter(([, list]) => list[0].route_id === 'r1');
  const points: PointStat[] = onRoute.map(([name, list]) => {
    const along = list.map(row => Number(row.along_route_ms)).filter(Number.isFinite);
    const s = stats(along);
    return { name, distanceKm: Number(list[0].distance_to_route_km) || null, rows: list.length, ...s,
      unit: 'm/s', label: 'Dòng chảy dọc tuyến (+ xuôi về Cần Thơ)' };
  });
  const sources = [...new Set(rows.map(row => row.source).filter(Boolean))];
  const warnings: string[] = [];
  if (!onRoute.length) warnings.push('Không có điểm nào gắn route_id = r1; chỉ hiển thị thông tin chung.');
  if (rows.some(row => row.data_type && row.data_type !== 'model_forecast')) warnings.push('Có dòng không phải model_forecast.');
  return {
    kind: 'csv', fileName, title: 'Bảng dòng chảy đã chuẩn hóa (CSV)',
    facts: [
      { label: 'Số dòng', value: rows.length.toLocaleString('vi-VN') },
      { label: 'Số điểm', value: `${byPoint.size} (trên tuyến r1: ${onRoute.length})` },
      { label: 'Khoảng thời gian', value: times.length ? `${fmtTime(Math.min(...times))} → ${fmtTime(Math.max(...times))}` : '—' },
      { label: 'Nguồn', value: sources.join('; ') || '—' },
    ],
    points, warnings,
  };
}

// ---------------------------------------------------------------- .dat (leaflet-velocity grids)

export interface GridRecord {
  header: { parameterCategory?: number; parameterNumber?: number; refTime?: string; lo1: number; la1: number; dx: number; dy: number; nx: number; ny: number };
  data: number[];
}

async function gunzip(bytes: Uint8Array): Promise<string> {
  const stream = new Blob([bytes as BlobPart]).stream().pipeThrough(new DecompressionStream('gzip'));
  return new Response(stream).text();
}

/** marinemekong .dat = one leading character + base64(gzip(JSON)) (or plain base64 JSON). */
export async function decodeMarineDat(text: string): Promise<GridRecord[]> {
  const trimmed = text.trim();
  const body = trimmed.length % 4 === 1 ? trimmed.slice(1) : trimmed;
  let binary: string;
  try { binary = atob(body); } catch { throw new Error('Tệp .dat không đúng định dạng base64 của marinemekong.'); }
  const bytes = Uint8Array.from(binary, char => char.charCodeAt(0));
  const json = bytes[0] === 0x1f && bytes[1] === 0x8b ? await gunzip(bytes) : binary;
  const parsed = JSON.parse(json);
  const records: GridRecord[] = Array.isArray(parsed) ? parsed : [parsed];
  if (!records.length || !records.every(r => r?.header && Array.isArray(r.data))) throw new Error('Không tìm thấy lưới dữ liệu trong tệp .dat.');
  return records;
}

function gridValue(record: GridRecord, latitude: number, longitude: number) {
  const { lo1, la1, dx, dy, nx, ny } = record.header;
  const i = Math.round((longitude - lo1) / dx), j = Math.round((la1 - latitude) / dy);
  if (i < 0 || j < 0 || i >= nx || j >= ny) return null;
  return { index: j * nx + i, value: record.data[j * nx + i] };
}

/** Nearest non-zero cell within a small window (land cells are zero in these grids). */
function nearestWetCell(records: GridRecord[], point: RoutePoint, window = 6) {
  const { lo1, la1, dx, dy, nx, ny } = records[0].header;
  const i0 = Math.round((point.longitude - lo1) / dx), j0 = Math.round((la1 - point.latitude) / dy);
  let best: { index: number; distance: number } | null = null;
  for (let dj = -window; dj <= window; dj++) for (let di = -window; di <= window; di++) {
    const i = i0 + di, j = j0 + dj;
    if (i < 0 || j < 0 || i >= nx || j >= ny) continue;
    const index = j * nx + i;
    if (!records.some(r => r.data[index])) continue;
    const distance = distanceKm(point.latitude, point.longitude, la1 - j * dy, lo1 + i * dx);
    if (!best || distance < best.distance) best = { index, distance };
  }
  return best;
}

export function summarizeDat(records: GridRecord[], fileName: string, points = ROUTE_POINTS): MarineSummary {
  const h = records[0].header;
  const lower = fileName.toLowerCase();
  const vector = records.length === 2;
  const variable = lower.includes('current') ? 'Dòng chảy' : lower.includes('wave') || lower.includes('wh') ? 'Sóng'
    : lower.includes('pressure') ? 'Khí áp' : lower.includes('wind') ? 'Gió' : 'Lưới dữ liệu';
  const unit = variable === 'Sóng' ? 'm' : variable === 'Khí áp' ? 'hPa' : 'm/s';
  const pointStats: PointStat[] = points.map(point => {
    const cell = nearestWetCell(records, point);
    if (!cell) return { name: point.name, distanceKm: null, rows: 0, min: null, mean: null, max: null, unit, label: 'Không có ô dữ liệu gần' };
    const value = vector ? Math.hypot(records[0].data[cell.index], records[1].data[cell.index]) : records[0].data[cell.index];
    return { name: point.name, distanceKm: cell.distance, rows: 1, min: value, mean: value, max: value, unit,
      label: vector ? 'Độ lớn vector tại ô gần nhất' : 'Giá trị tại ô gần nhất' };
  });
  const warnings = ['Mỗi tệp .dat chỉ có 1 mốc giờ; lưới khoảng 900 m nên sông hẹp có thể bị đánh giá thấp.'];
  if (gridValue(records[0], points[0].latitude, points[0].longitude) === null) warnings.push('Tuyến nằm ngoài phạm vi lưới.');
  return {
    kind: 'dat', fileName, title: `${variable} – lưới marinemekong (.dat)`,
    facts: [
      { label: 'Thời điểm (refTime)', value: h.refTime ?? '—' },
      { label: 'Số lớp', value: `${records.length}${vector ? ' (u, v)' : ''}` },
      { label: 'Lưới', value: `${h.nx} × ${h.ny} ô, bước ${(h.dx * 111).toFixed(2)} km` },
      { label: 'Phạm vi', value: `${(h.la1 - (h.ny - 1) * h.dy).toFixed(2)}–${h.la1.toFixed(2)}°N, ${h.lo1.toFixed(2)}–${(h.lo1 + (h.nx - 1) * h.dx).toFixed(2)}°E` },
    ],
    points: pointStats, warnings,
  };
}

// ---------------------------------------------------------------- Delft3D FM NetCDF (.nc)

interface H5Dataset { shape: number[]; value: unknown; slice(ranges: [number, number][]): ArrayLike<number>; attrs: Record<string, { value: unknown }> }
interface H5File { get(path: string): H5Dataset | null; keys(): string[]; attrs: Record<string, { value: unknown }>; close(): void }
export interface H5Module { ready: Promise<{ FS: { writeFile(path: string, data: Uint8Array): void; unlink(path: string): void } }>; File: new (path: string, mode: string) => H5File }

const attr = (file: H5File, key: string) => (file.attrs[key]?.value ?? '') as string;

export async function summarizeDelft(buffer: ArrayBuffer, fileName: string, h5?: H5Module, points = ROUTE_POINTS): Promise<MarineSummary> {
  const module = h5 ?? ((await import('h5wasm')).default as unknown as H5Module);
  const { FS } = await module.ready;
  const path = `/marine-${Date.now()}.nc`;
  FS.writeFile(path, new Uint8Array(buffer));
  const file = new module.File(path, 'r');
  try {
    const need = ['time', 'mesh2d_face_x', 'mesh2d_face_y', 'mesh2d_s1', 'mesh2d_waterdepth', 'mesh2d_ucx', 'mesh2d_ucy'];
    const keys = file.keys();
    const missing = need.filter(key => !keys.includes(key));
    if (missing.length) throw new Error(`Không phải tệp Delft3D FM của marinemekong (thiếu ${missing.join(', ')}).`);
    const time = file.get('time')!;
    const origin = Date.parse(String(time.attrs.units?.value ?? '').split('since ')[1] ?? '');
    const seconds = Array.from(time.value as ArrayLike<number>);
    const times = seconds.map(s => origin + s * 1000);
    const fx = file.get('mesh2d_face_x')!.value as ArrayLike<number>;
    const fy = file.get('mesh2d_face_y')!.value as ArrayLike<number>;
    const steps = file.get('mesh2d_s1')!.shape[0];
    const pointStats: PointStat[] = [];
    for (const point of points) {
      // Coarse pre-filter by bounding box, then exact distance on candidates.
      const candidates: { index: number; distance: number }[] = [];
      for (let k = 0; k < fx.length; k++) {
        if (Math.abs(fy[k] - point.latitude) > 0.02 || Math.abs(fx[k] - point.longitude) > 0.02) continue;
        candidates.push({ index: k, distance: distanceKm(point.latitude, point.longitude, fy[k], fx[k]) });
      }
      candidates.sort((a, b) => a.distance - b.distance);
      const wet = candidates.slice(0, 12).find(c => {
        const depth = Array.from(file.get('mesh2d_waterdepth')!.slice([[0, steps], [c.index, c.index + 1]]));
        return Math.min(...depth) > 0.3;
      });
      if (!wet) { pointStats.push({ name: point.name, distanceKm: null, rows: 0, min: null, mean: null, max: null, unit: 'm', label: 'Không có ô nước gần' }); continue; }
      const level = Array.from(file.get('mesh2d_s1')!.slice([[0, steps], [wet.index, wet.index + 1]]));
      const u = Array.from(file.get('mesh2d_ucx')!.slice([[0, steps], [wet.index, wet.index + 1]]));
      const v = Array.from(file.get('mesh2d_ucy')!.slice([[0, steps], [wet.index, wet.index + 1]]));
      pointStats.push({ name: point.name, distanceKm: wet.distance, rows: steps, ...stats(level), unit: 'm', label: 'Mực nước mô hình' });
      pointStats.push({ name: point.name, distanceKm: wet.distance, rows: steps, ...stats(u.map((x, i) => Math.hypot(x, v[i]))), unit: 'm/s', label: 'Tốc độ dòng chảy' });
    }
    return {
      kind: 'nc', fileName, title: attr(file, 'title') || 'Delft3D FM (.nc)',
      facts: [
        { label: 'Ngày (giờ VN) theo tệp', value: attr(file, 'local_day') || '—' },
        { label: 'Nhãn thời gian trong tệp', value: times.length ? `${fmtTime(times[0])} → ${fmtTime(times[times.length - 1])} (${steps} mốc)` : '—' },
        { label: 'Số ô lưới', value: fx.length.toLocaleString('vi-VN') },
        { label: 'Nguồn mô hình', value: attr(file, 'source') || attr(file, 'institution') || '—' },
      ],
      points: pointStats,
      warnings: [
        'Nhãn thời gian của tệp Delft trễ khoảng 7 giờ so với quan trắc MRC khi đối chiếu tháng 12/2025; giờ hiển thị là nhãn gốc, chưa hiệu chỉnh.',
        'Mốc cao độ mực nước của mô hình chưa được xác minh với mốc Hòn Dấu của hệ thống.',
      ],
    };
  } finally {
    file.close();
    try { FS.unlink(path); } catch { /* already removed */ }
  }
}
