import { useEffect, useId, useMemo, useState } from 'react';
import type { LongitudinalModel } from '../../services/longitudinalSimulation';

type Reading = ReturnType<LongitudinalModel['at']>;
const HEIGHT = 250;
const LEFT = 58;
const TOP = 28;
const BOTTOM = 202;

function paths(rows: [number, number | null][], x: (v: number) => number, y: (v: number) => number) {
  const result: string[] = [];
  let active: string[] = [];
  for (const [distance, z] of rows) {
    if (z === null) { if (active.length > 1) result.push(active.join(' ')); active = []; }
    else active.push(`${active.length ? 'L' : 'M'}${x(distance).toFixed(2)},${y(z).toFixed(2)}`);
  }
  if (active.length > 1) result.push(active.join(' '));
  return result;
}

export function SurveySections({ model, reading, onSeek, focusKm, elapsed }: {
  model: LongitudinalModel; reading: Reading; onSeek: (minutes: number) => void; focusKm?: number; elapsed: number;
}) {
  const id = useId().replaceAll(':', '');
  const [showPoints, setShowPoints] = useState(true);
  const [compact, setCompact] = useState(() => window.matchMedia('(max-width: 720px)').matches);
  useEffect(() => {
    const query = window.matchMedia('(max-width: 720px)');
    const update = () => setCompact(query.matches);
    query.addEventListener('change', update);
    return () => query.removeEventListener('change', update);
  }, []);
  const width = compact ? 460 : 900;
  const rightEdge = width - 24;
  const surface = model.reconstruction;
  const values = useMemo(() => surface?.sections.flatMap((row) => row.elevationsM.filter((v): v is number => v !== null)) ?? [], [surface]);
  const floor = Math.floor(Math.min(-5, ...values) / 5) * 5 - 2;
  const position = focusKm ?? reading.chainage;
  const stage = model.water(position, elapsed);
  const bridge = model.bridges.find(b => Math.abs(position - b.chainageKm) <= b.deckLengthM / 2000);
  const ceiling = Math.max(2, stage ?? 0, ...model.bridges.map(b => b.soffitElevationM + 6));
  const y = (z: number) => BOTTOM - (z - floor) / (ceiling - floor) * (BOTTOM - TOP);
  const offsets = surface?.offsetsM ?? [-1000, 1000];
  const first = offsets[0];
  const last = offsets.at(-1) ?? 1000;
  const x = (offset: number) => LEFT + (offset - first) / (last - first) * (rightEdge - LEFT);
  const alongX = (km: number) => LEFT + km / model.routeLength * (rightEdge - LEFT);
  const cross: [number, number | null][] = offsets.map((offset) => [offset, model.measuredSurfaceBed(position, offset)]);
  const crossPaths = paths(cross, x, y);
  const center: [number, number | null][] = surface?.sections.map((row) => [row.chainageKm, model.measuredSurfaceBed(row.chainageKm)]) ?? [];
  const centerPaths = paths(center, alongX, y);
  const sourcePoints = surface?.displayedSourcePoints ?? [];
  const bandM = (surface?.alongStepM ?? 250) / 2;
  const crossPoints = sourcePoints.filter(([km]) => Math.abs(km - position) * 1000 <= bandM);
  const stride = Math.max(1, Math.ceil(sourcePoints.length / 1000));
  const ticks = Array.from({ length: 6 }, (_, i) => floor + (ceiling - floor) * i / 5);
  const axes = <>{ticks.map((z) => <g key={z}><line x1={LEFT} x2={rightEdge} y1={y(z)} y2={y(z)} stroke="#cad8df" strokeDasharray="3 4" />
    <text x={LEFT - 9} y={y(z) + 4} textAnchor="end">{z.toFixed(1)}</text></g>)}<text x={LEFT} y="15">Cao độ Hòn Dấu (m)</text></>;

  return <section className="sim-survey-sections" aria-label="Mặt cắt đầy đủ từ điểm đo">
    <header><div><span className="sim-eyebrow">Châu Đốc → Cần Thơ</span><h3>Mặt cắt dọc và ngang từ điểm đo</h3></div>
      <label><input type="checkbox" checked={showPoints} onChange={(e) => setShowPoints(e.target.checked)} /> Hiện điểm đo</label></header>
    <div className="sim-section-position"><label htmlFor={`${id}-position`}>Vị trí mặt cắt <strong>Km {position.toFixed(3)}</strong></label>
      <input id={`${id}-position`} aria-label="Vị trí mặt cắt theo km" type="range" min="0" max={model.routeLength} step="0.05" value={position}
        onChange={(e) => { const elapsed = model.elapsedAt(Number(e.target.value)); if (elapsed !== null) onSeek(elapsed); }} />
      <span>0 — {model.routeLength.toFixed(1)} km</span></div>
    <div className="sim-section-chart">
      <h4>Mặt cắt ngang · Km {position.toFixed(3)} {bridge && `· ${bridge.name}`}</h4>
      <svg viewBox={`0 0 ${width} ${HEIGHT}`} role="img" aria-label={`Cao độ đáy ngang tuyến tại km ${position.toFixed(3)}`}>
        <defs><pattern id={`${id}-gap`} width="8" height="8" patternUnits="userSpaceOnUse"><path d="M0,8 L8,0" stroke="#d8e2e8" strokeWidth="1" /></pattern></defs>
        <rect x={LEFT} y={TOP} width={rightEdge - LEFT} height={BOTTOM - TOP} fill="#f5f8fa" />
        {cross.slice(0, -1).map(([offset, z], i) => z === null || cross[i + 1][1] === null
          ? <rect key={offset} x={x(offset)} y={TOP} width={x(cross[i + 1][0]) - x(offset)} height={BOTTOM - TOP} fill={`url(#${id}-gap)`} /> : null)}
        {axes}
        <line x1={x(0)} x2={x(0)} y1={TOP} y2={BOTTOM} stroke="#438799" strokeDasharray="5 4" />
        <line x1={LEFT} x2={rightEdge} y1={y(0)} y2={y(0)} stroke="#98aeb9" strokeDasharray="5 4" />
        {crossPaths.map((path, i) => <path key={i} d={path} fill="none" stroke="#b17438" strokeWidth="2.7" />)}
        {showPoints && crossPoints.map(([, offset, z, record]) => <circle key={record} cx={x(offset)} cy={y(z)} r="2.5" fill="#146d81"><title>Điểm đo #{record} · {z.toFixed(2)} m</title></circle>)}
        {stage !== null && <line x1={LEFT} x2={rightEdge} y1={y(stage)} y2={y(stage)} stroke="#069bc0" strokeWidth="2.5" />}
        {bridge && <g aria-label={bridge.name}>
          <title>{bridge.name} · khoang {bridge.spanWidthM} m · đáy dầm {bridge.soffitElevationM} m</title>
          {[-1, 1].map(side => <line key={side} x1={x(side * bridge.spanWidthM / 2)} x2={x(side * bridge.spanWidthM / 2)}
            y1={y(bridge.soffitElevationM)} y2={y(model.measuredSurfaceBed(position, side * bridge.spanWidthM / 2) ?? floor)} stroke="#616d76" strokeWidth="2" />)}
          <line x1={x(-bridge.spanWidthM)} x2={x(bridge.spanWidthM)} y1={y(bridge.soffitElevationM)-2} y2={y(bridge.soffitElevationM)-2} stroke="#684889" strokeWidth="4" />
        </g>}
        {[-1000, -500, 0, 500, 1000].filter((offset) => offset >= first && offset <= last).map((offset) => <text key={offset} x={x(offset)} y="222" textAnchor="middle">{offset} m</text>)}
        <text x={(LEFT + rightEdge) / 2} y="244" textAnchor="middle">Khoảng lệch ngang so với tuyến tham chiếu</text>
      </svg>
      {!crossPaths.length && <p className="sim-section-empty-note">Chưa đủ điểm bao quanh lát cắt này để nội suy; các chấm là điểm đo gần lát cắt.</p>}
    </div>
    <div className="sim-section-chart">
      <h4>Mặt cắt dọc toàn tuyến · chọn vị trí bằng thanh trượt</h4>
      <svg viewBox={`0 0 ${width} ${HEIGHT}`} role="img" aria-label="Cao độ đáy dọc tuyến Châu Đốc Cần Thơ">
        <rect x={LEFT} y={TOP} width={rightEdge - LEFT} height={BOTTOM - TOP} fill="#f5f8fa" />{axes}
        {surface?.sections.map((row, i) => {
          const zs = row.elevationsM.filter((z): z is number => z !== null);
          const next = surface.sections[i + 1];
          return zs.length ? <line key={row.chainageKm} x1={alongX(row.chainageKm)} x2={alongX(row.chainageKm)} y1={y(Math.max(...zs))} y2={y(Math.min(...zs))} stroke="#d4b18b" strokeWidth="2" />
            : next ? <rect key={row.chainageKm} x={alongX(row.chainageKm)} y={TOP} width={Math.max(1, alongX(next.chainageKm) - alongX(row.chainageKm))} height={BOTTOM - TOP} fill={`url(#${id}-gap)`} /> : null;
        })}
        {showPoints && sourcePoints.filter((_, i) => i % stride === 0).map(([km, , z, record]) => <circle key={record} cx={alongX(km)} cy={y(z)} r="1.3" fill="#146d81" opacity=".55" />)}
        {centerPaths.map((path, i) => <path key={i} d={path} fill="none" stroke="#985a21" strokeWidth="2" />)}
        {model.bridges.map(b => <g key={b.id} aria-label={b.name}><title>{b.name} · km {b.chainageKm.toFixed(3)}</title>
          <line x1={alongX(b.chainageKm)} x2={alongX(b.chainageKm)} y1={y(b.soffitElevationM)} y2={BOTTOM} stroke="#70538b" strokeDasharray="4 3" />
          <rect x={alongX(b.chainageKm)-5} y={y(b.soffitElevationM)-3} width="10" height="3" fill="#684889" />
          <text x={alongX(b.chainageKm)+6} y={y(b.soffitElevationM)-3}>{b.name}</text></g>)}
        <line x1={alongX(position)} x2={alongX(position)} y1={TOP} y2={BOTTOM} stroke="#dc5d32" strokeWidth="2" />
        {(compact ? [0, 40, 80, model.routeLength] : [0, 20, 40, 60, 80, 100, model.routeLength]).map((km) => <text key={km} x={alongX(km)} y="224" textAnchor="middle">{km.toFixed(km === model.routeLength ? 1 : 0)} km</text>)}
      </svg>
    </div>
    <footer><span><i className="point" /> Điểm đo 2018</span><span><i className="line" /> Đáy nội suy TIN</span><span><i className="range" /> Khoảng cao độ ngang tuyến</span><span><i className="gap" /> Thiếu dữ liệu</span></footer>
    <p>{surface ? `${surface.sections.length} mặt cắt · bước dọc ${surface.alongStepM} m · bước ngang ${surface.lateralStepM} m · ${surface.sourcePointCount.toLocaleString('vi-VN')} điểm hỗ trợ. Điểm trên mặt cắt ngang thuộc dải ±${bandM} m theo lý trình.` : 'Chưa dựng được mặt cắt ngang từ nguồn điểm đo.'}
      {' '}Phần nội suy không tự đại diện cho bờ sông hay đáy khảo sát mới. {reading.stage === null ? 'Chưa có mặt nước phù hợp để tính độ sâu và UKC.' : ''}</p>
  </section>;
}
