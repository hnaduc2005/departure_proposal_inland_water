import { useEffect, useId, useMemo, useState } from 'react';
import type { LongitudinalModel } from '../../services/longitudinalSimulation';
import { formatMetric } from '../../services/simulationApi';
import { CONDITION_META } from './simulationStatus';

type Props = { model: LongitudinalModel; elapsed: number; onSeek: (minutes: number) => void };
type Row = { km: number; bed: number | null; high: number | null; water: number | null; assumed: boolean };

function line(rows: Row[], read: (row: Row) => number | null, x: (km: number) => number, y: (z: number) => number) {
  let active = false;
  return rows.map((row) => {
    const z = read(row);
    if (z === null) { active = false; return ''; }
    const command = active ? 'L' : 'M'; active = true;
    return `${command}${x(row.km).toFixed(2)},${y(z).toFixed(2)}`;
  }).join(' ');
}

export function ChannelProfile({ model, elapsed, onSeek }: Props) {
  const id = useId().replaceAll(':', '');
  const [compact,setCompact]=useState(()=>window.matchMedia('(max-width:720px)').matches);
  useEffect(()=>{ const query=window.matchMedia('(max-width:720px)'); const update=()=>setCompact(query.matches);
    query.addEventListener('change',update); return()=>query.removeEventListener('change',update); },[]);
  const reading = model.at(elapsed);
  const positions = useMemo(() => [...new Set([0, ...model.bedKnots, model.routeLength])].sort((a,b) => a-b), [model]);
  const rows: Row[] = positions.map((km) => ({ km, bed: model.bed(km), high: model.highestBed(km, km),
    water: model.water(km, elapsed), assumed: ['interpolated_gap', 'edge_assumption'].includes(model.bedSource(km)) }));
  const issues = model.passages.filter(({ segment }) => segment.status !== 'SAFE');
  const restricted = issues.filter(({ segment }) => segment.status === 'RESTRICTED');
  const width=compact?460:1000, height=290, left=58, right=width-22, top=28, bottom=232;
  const validBed=rows.flatMap(r=>r.bed===null?[]:[r.bed]);
  const validWater=rows.flatMap(r=>r.water===null?[]:[r.water]);
  const floor=Math.floor(Math.min(-5,...validBed)/5)*5-2;
  const ceiling=Math.max(5,...validWater)+2;
  const x=(km:number)=>left+km/model.routeLength*(right-left);
  const y=(z:number)=>bottom-(z-floor)/(ceiling-floor)*(bottom-top);
  const marker=x(reading.chainage);
  const draft=model.draft;
  const seek=(km:number)=>{ const at=model.elapsedAt(km); if(at!==null) onSeek(at); };
  return <section className="sim-channel-profile" aria-label="Mặt cắt đáy luồng toàn hành trình">
    <header><div><strong>Đáy luồng toàn tuyến và vị trí tàu</strong><small>Châu Đốc → Cần Thơ · Km {reading.chainage.toFixed(3)} / {model.routeLength.toFixed(1)}</small></div>
      <span>Mớn nước {formatMetric(draft,'m')} · UKC tĩnh tại tàu {formatMetric(reading.ukc,'m')}{reading.assumedBed ? ' · đáy giả định' : ''}</span></header>
    <svg viewBox={`0 0 ${width} ${height}`} className={compact?'is-compact':undefined} role="img" aria-label={`Thuyền tại km ${reading.chainage.toFixed(3)} trên mặt cắt đáy luồng`}
      onClick={(e)=>{ const bounds=e.currentTarget.getBoundingClientRect(); const px=(e.clientX-bounds.left)/bounds.width*width;
        if(px>=left&&px<=right) seek((px-left)/(right-left)*model.routeLength); }}>
      <defs><pattern id={`${id}-assumed`} width="7" height="7" patternUnits="userSpaceOnUse"><path d="M0,7 L7,0" stroke="#d4ad6a" strokeWidth="1" /></pattern></defs>
      <rect x={left} y={top} width={right-left} height={bottom-top} fill="#f0f8fc" />
      {Array.from({length:6},(_,i)=>floor+(ceiling-floor)*i/5).map(z=><g key={z}>
        <line x1={left} x2={right} y1={y(z)} y2={y(z)} stroke="#cbdce5" strokeDasharray="3 5" />
        <text x={left-8} y={y(z)+4} textAnchor="end">{z.toFixed(1)}</text></g>)}
      <text x={left} y="15">Cao độ Hòn Dấu (m)</text>
      {rows.slice(0,-1).map((row,i)=>{const next=rows[i+1]; if(row.bed===null||next.bed===null)return null;
        return <path key={row.km} d={`M${x(row.km)},${bottom} L${x(row.km)},${y(row.bed)} L${x(next.km)},${y(next.bed)} L${x(next.km)},${bottom}Z`}
          fill={row.assumed||next.assumed?`url(#${id}-assumed)`:'#c1a17c'} opacity=".75" />;})}
      {rows.slice(0,-1).map((row,i)=>{const next=rows[i+1];
        if(row.water===null||next.water===null||draft===null||row.high===null||next.high===null)return null;
        const limit0=row.water-draft-reading.requiredUKC, limit1=next.water-draft-reading.requiredUKC;
        const a=limit0-row.high,b=limit1-next.high;
        if(a>=0&&b>=0)return null;
        const lo=a>0?a/(a-b):0,hi=b>0?a/(a-b):1;
        const mix=(a:number,b:number,t:number)=>a+(b-a)*t;
        const x0=x(mix(row.km,next.km,lo)),x1=x(mix(row.km,next.km,hi));
        return <path key={row.km} d={`M${x0},${y(mix(row.high,next.high,lo))} L${x1},${y(mix(row.high,next.high,hi))} L${x1},${y(mix(limit0,limit1,hi))} L${x0},${y(mix(limit0,limit1,lo))}Z`}
          fill="#ef6a4e" opacity=".65" />;})}
      <path d={line(rows,r=>r.bed,x,y)} fill="none" stroke="#8d5b32" strokeWidth="2" />
      <path d={line(rows,r=>r.high,x,y)} fill="none" stroke="#c77d29" strokeWidth="1.6" strokeDasharray="4 3" />
      <path d={line(rows,r=>r.water,x,y)} fill="none" stroke="#028ca6" strokeWidth="2.5" />
      {draft!==null&&<path d={line(rows,r=>r.water===null?null:r.water-draft,x,y)} fill="none" stroke="#147b80" strokeWidth="1.2" strokeDasharray="6 4" />}
      {restricted.map(({ segment, from, to }) => <g key={segment.id} aria-label={`Đoạn hạn chế km ${from.toFixed(1)}–${to.toFixed(1)}`}>
        <title>{`${segment.name}: UKC đánh giá ${formatMetric(segment.ukcM, 'm')}, yêu cầu ${formatMetric(segment.requiredUKCM, 'm')}. Cận dưới mực nước và squat trên cả đoạn.`}</title>
        <rect x={x(from)} y={top} width={x(to)-x(from)} height={bottom-top} fill="#ef4444" fillOpacity=".12" stroke="#cf3838" strokeDasharray="4 3" />
      </g>)}
      {model.bridges.map(bridge => <g key={bridge.id} onClick={event => { event.stopPropagation(); seek(bridge.chainageKm); }}>
        <title>{`${bridge.name} · km ${bridge.chainageKm.toFixed(3)}${bridge.assumed ? ' · giả lập' : ''}`}</title>
        <line x1={x(bridge.chainageKm)} x2={x(bridge.chainageKm)} y1={top} y2={bottom} stroke="#714698" strokeWidth="1.6" strokeDasharray="4 3" />
        <text x={x(bridge.chainageKm) + 5} y={top + 14} style={{ fill: '#714698', fontWeight: 700 }}>{bridge.name}</text>
      </g>)}
      <line x1={marker} x2={marker} y1={top} y2={bottom} stroke="#b73130" strokeWidth="1.5" />
      {reading.stage!==null&&reading.keel!==null&&<g aria-label="Thân tàu và mớn nước trên mặt cắt">
        <path d={`M${marker-14},${y(reading.stage)-2} L${marker+17},${y(reading.stage)-2} L${marker+10},${y(reading.keel)} L${marker-10},${y(reading.keel)}Z`}
          fill={reading.ukcStatus==='danger'?'#cf3838':'#244a5b'} stroke="#fff" strokeWidth="1" />
        <rect x={marker-9} y={y(reading.stage)-9} width="8" height="7" fill="#f5f1d5" stroke="#244a5b" />
        <text x={Math.min(right-30,Math.max(left+30,marker))} y={y(reading.stage)-16} textAnchor="middle">Tàu</text>
      </g>}
      {(compact?[0,40,80,model.routeLength]:[0,20,40,60,80,100,model.routeLength]).filter(k=>k<=model.routeLength).map(k=><text key={k} x={x(k)} y="254" textAnchor={k===model.routeLength?'end':'middle'}>{k.toFixed(k===model.routeLength?1:0)} km</text>)}
      <text x={(left+right)/2} y="280" textAnchor="middle">Nhấn trên mặt cắt để đưa tàu đến vị trí cần xem</text>
    </svg>
    <div className="sim-channel-key"><span>━ {model.corridorMatched ? 'Đáy nội suy tại tim vệt chạy' : 'Đáy gần tuyến'}</span><span>┄ {model.corridorMatched ? 'Đáy cao nhất trong bề ngang tàu' : 'Điểm cạn lân cận'}</span><span>━ Mặt nước</span><span>┄ Đáy tàu H − T</span><span>▧ Đáy giả định</span><span className="danger">■ Thiếu UKC tĩnh tại giờ đang xem</span><span className="danger">▣ Đoạn hạn chế theo đánh giá hành trình</span>{model.bridges.length > 0 && <span style={{ color: '#714698' }}>┊ Vị trí cầu{model.bridges.some(bridge => bridge.assumed) && ' có thông số giả lập'}</span>}</div>
    <div className="sim-shoal-list" aria-label="Đánh giá các đoạn hành trình">
      <strong>{restricted.length ? `${restricted.length} đoạn hạn chế theo đánh giá hành trình` : issues.length ? `${issues.length} đoạn cảnh báo hoặc thiếu dữ liệu đánh giá` : 'Không có đoạn hạn chế hoặc cảnh báo theo đánh giá hành trình'}</strong>
      {issues.map(({ segment, from, to })=><button type="button" key={segment.id} onClick={()=>seek((from+to)/2)}>
        {CONDITION_META[segment.status].label} · Km {from.toFixed(2)}–{to.toFixed(2)} · UKC đánh giá {formatMetric(segment.ukcM, 'm')} / yêu cầu {formatMetric(segment.requiredUKCM, 'm')}</button>)}
    </div>
    <p>UKC tĩnh tại tàu dùng mặt nước dự báo tại vị trí đang xem, chưa trừ squat. Đánh giá hành trình dùng cận dưới mực nước trong thời gian qua đoạn, đáy cao nhất dưới vệt chạy trên cả đoạn và trừ squat. Vùng khoanh đỏ biểu thị đoạn bị hạn chế, không có nghĩa mọi vị trí trong đoạn đều cạn.</p>
    <p>{model.fillBedGaps && !model.supportedBedCount ? 'Không có điểm đáy hợp lệ để dựng nội suy.' : model.fillBedGaps ? 'Đáy nối tuyến tính qua khoảng trống; đầu/cuối thiếu dùng điểm gần nhất. Sọc vàng là phần giả định. Mặt cắt 3D kéo ngang từ biên dạng dọc, chưa phải đo đạc đầy đủ bề ngang.' : 'Giữ khoảng trống đáy chưa có dữ liệu.'} Biểu tượng tàu trên toàn tuyến được phóng to theo phương ngang; mớn nước theo trục cao độ. UKC ở đây là kịch bản mô phỏng.</p>
  </section>;
}
