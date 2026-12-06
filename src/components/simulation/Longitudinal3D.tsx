import { Canvas } from '@react-three/fiber';
import { Camera, Eye, MoveHorizontal, TriangleAlert, Waves } from 'lucide-react';
import { useCallback, useState } from 'react';
import { formatDateTime } from '../../services/api';
import type { Contact, LongitudinalModel } from '../../services/longitudinalSimulation';
import { formatMetric } from '../../services/simulationApi';
import type { SimulationResult } from '../../types/simulation';
import { LongitudinalScene, type SectionCamera } from './LongitudinalScene';
import { WebGLBoundary } from './Simulation3D';
import { CONDITION_META } from './simulationStatus';

type Reading = ReturnType<LongitudinalModel['at']>;

interface SectionProps {
  model: LongitudinalModel;
  reading: Reading;
  result: SimulationResult;
  elapsed: number;
  firstContact: Contact | null;
}

function contactLabel(contact: Contact) {
  if (contact.kind === 'grounding') return 'Nguy cơ mắc cạn';
  return contact.sideImpact ? 'Thân tàu chạm giới hạn khoang cầu' : `Nguy cơ va cầu ${contact.bridge?.name ?? ''}`.trim();
}

function contactTime(model: LongitudinalModel, minutes: number) {
  return formatDateTime(new Date(model.departureMs + minutes * 60_000).toISOString());
}

function sectionExtent(model: LongitudinalModel) {
  return Math.max(92, (model.length ?? 0) * 1.35);
}

export function Longitudinal3D({ model, reading, result, elapsed, firstContact, onVesselSelect, fullSection = false, focusKm }: SectionProps & {
  onVesselSelect: () => void; fullSection?: boolean; focusKm?: number;
}) {
  const [camera, setCamera] = useState<SectionCamera>(fullSection ? 'cross' : 'perspective');
  const [revision, setRevision] = useState(0);
  const [transparent, setTransparent] = useState(true);
  const [lost, setLost] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const onContextLost = useCallback(() => setLost(true), []);
  const reset = () => { setLost(false); setLoaded(false); setAttempt((count) => count + 1); };
  const extent = sectionExtent(model);
  const contact = reading.contact ?? (firstContact && Math.abs(elapsed - firstContact.elapsed) < 1e-6 ? firstContact : null);
  const bedLegend = fullSection && model.reconstruction ? 'Mặt cắt từ điểm đo · giữ khoảng trống thiếu dữ liệu' : model.corridorMatched
    ? reading.assumedBed ? 'Đáy nối khoảng trống · giả định' : 'Đáy TIN theo bề ngang tàu'
    : model.fillBedGaps ? reading.assumedBed ? 'Đáy nội suy giả định tại tàu' : 'Điểm đáy gần tuyến · có nối các đoạn thiếu'
      : model.reconstruction ? 'Mặt đáy nội suy từ điểm đo 2018' : model.sampled ? 'Điểm đo đáy gần tuyến · không có mặt cắt ngang'
        : model.surveyed ? 'Mặt cắt khảo sát' : 'Mặt cắt giả định';
  const fallback = <div className="sim-scene-fallback"><TriangleAlert size={27} /><h3>Không thể dựng mặt cắt WebGL</h3>
    <p>Có thể xem cao độ, khoảng hở và thời điểm ở bảng thông số.</p><button type="button" className="btn-secondary" onClick={reset}>Thử lại mặt cắt 3D</button></div>;
  return <section className="sim-scene-shell sim-section-shell" aria-label={fullSection ? 'Mặt cắt ngang sông 3D' : 'Mặt cắt dọc sông 3D'} data-contact={contact?.kind}>
    <div className="sim-scene-toolbar">
      <div className="sim-camera-controls" aria-label="Góc nhìn mặt cắt">
        {fullSection && <button type="button" aria-pressed={camera === 'cross'} onClick={() => setCamera('cross')}>Nhìn dọc luồng</button>}
        <button type="button" className={camera === 'perspective' ? 'is-active' : ''} aria-pressed={camera === 'perspective'} onClick={() => setCamera('perspective')}><Eye size={15} /> Phối cảnh</button>
        <button type="button" className={camera === 'side' ? 'is-active' : ''} aria-pressed={camera === 'side'} onClick={() => setCamera('side')}><MoveHorizontal size={15} /> Góc ngang</button>
        <button type="button" className={transparent ? 'is-active' : ''} aria-pressed={transparent} onClick={() => setTransparent(!transparent)} title="Thay đổi độ trong của mặt nước"><Waves size={15} /> Nước trong</button>
        <button type="button" aria-label="Đặt lại camera mặt cắt" onClick={() => setRevision((count) => count + 1)}><Camera size={16} /></button>
      </div>
      <span className="sim-section-chainage">Km {(focusKm ?? reading.chainage).toFixed(3)}</span>
    </div>
    <div className="sim-scene-canvas">
      {lost ? fallback : <WebGLBoundary key={attempt} fallback={fallback}>
        {!loaded && <div role="status" className="sim-canvas-loading">Đang dựng mặt cắt…</div>}
        <Canvas camera={{ position: [-17, 23, 93], fov: 43, near: .2, far: 1200 }} dpr={1} frameloop="demand"
          onCreated={() => setLoaded(true)} fallback={fallback}>
          <LongitudinalScene model={model} reading={contact ? { ...reading, contact } : reading} elapsed={elapsed} extent={extent}
            vessel={result.vessel} cameraMode={camera} cameraRevision={revision} transparent={transparent} focusKm={focusKm} fullSection={fullSection}
            onVesselSelect={onVesselSelect} onContextLost={onContextLost} />
        </Canvas>
      </WebGLBoundary>}
    </div>
    <div className="sim-section-key"><span><i className="stage" /> Mặt nước</span><span><i className="bed" /> Đáy sông</span>
      <span><i className="bridge" /> Đáy cầu</span><small>Tỷ lệ các trục 1:1 · {bedLegend}</small></div>
    {contact ? <div className="sim-section-alert danger" role="status"><TriangleAlert size={18} /><strong>{contactLabel(contact)}</strong></div>
      : !model.datumAligned ? <div className="sim-section-alert" role="status"><Waves size={17} />Tàu và mặt phẳng 0 m Hòn Dấu là minh họa · chưa có mặt nước đánh giá UKC</div>
        : reading.stage === null ? <div className="sim-section-alert" role="status"><Waves size={17} />Chưa có dự báo tại thời điểm này · tàu đặt trên mặt phẳng minh họa</div>
        : !model.hasHull ? <div className="sim-section-alert" role="status">Thiếu L, B hoặc T để dựng thân tàu theo tỷ lệ</div>
          : model.height === null && reading.crossing.length > 0 ? <div className="sim-section-alert" role="status">Thiếu chiều cao phần nổi để hiển thị tàu dưới cầu</div> : null}
  </section>;
}

export function LongitudinalMetrics({ model, reading, result, elapsed, firstContact, onSeek, onCloseVessel }: SectionProps & {
  onSeek: (elapsed: number) => void;
  onCloseVessel: () => void;
}) {
  const { ukcStatus, requiredUKC } = reading;
  const assessment = reading.assessment;
  const segment = assessment?.segment;
  const ukcLabels = { unknown: 'Chưa đủ dữ liệu', danger: 'Nguy cơ mắc cạn', warning: 'Dưới ngưỡng UKC', safe: model.surveyed ? 'Đạt UKC tĩnh' : 'Đạt theo kịch bản' };
  const upcoming = model.bridges.find((bridge) => reading.crossing.includes(bridge) || bridge.chainageKm > reading.chainage);
  const crossing = !!upcoming && reading.crossing.includes(upcoming);
  const passage = upcoming ? model.bridgePassage(upcoming, elapsed, crossing) : null;
  const profile = result.longitudinalProfile;
  const reach = sectionExtent(model) / 1000;
  const left = Math.max(0, reading.chainage - reach);
  const right = Math.min(model.routeLength, reading.chainage + reach);
  const beds = [left, ...model.bedKnots.filter((km) => km > left && km < right), right].map((km) => model.bed(km));
  const lowest = beds.every((value) => value !== null) ? Math.min(...beds as number[]) : null;

  return <>
    <section className="sim-panel sim-section-metrics" aria-label="Thông số mặt cắt">
      <div className="sim-panel-heading"><h3>Mặt cắt tại tàu</h3><span className={`sim-section-state ${ukcStatus}`}>{ukcLabels[ukcStatus]}</span></div>
      <p className="sim-section-provenance">{contactTime(model, elapsed)} · {result.forecastRun.modelName}{!model.datumAligned ? ' · chưa chuyển mốc cao độ' : reading.stage === null ? ' · thiếu dự báo' : ' · dự báo theo lý trình'}</p>
      <dl>
        <div><dt>Cao độ mặt nước</dt><dd>{formatMetric(reading.stage, 'm')}</dd></div>
        {!model.datumAligned && <div><dt>Mực nước dự báo (mốc gốc)</dt><dd>{formatMetric(reading.rawStage, 'm')}</dd></div>}
        <div><dt>{reading.assumedBed ? 'Cao độ đáy nối khoảng trống (kịch bản)' : model.corridorMatched ? 'Cao độ đáy TIN tại vệt chạy (Hòn Dấu)' : model.sampled ? 'Cao độ điểm đáy gần tuyến (Hòn Dấu)' : 'Cao độ đáy tim luồng'}</dt><dd>{formatMetric(reading.bedElevation, 'm')}</dd></div>
        <div><dt>Đáy tim luồng thấp nhất trong lát cắt</dt><dd>{formatMetric(lowest, 'm')}</dd></div>
        <div><dt>Độ sâu tại tâm tàu</dt><dd>{formatMetric(reading.depth, 'm')}</dd></div>
        <div><dt>Mớn nước</dt><dd>{formatMetric(model.draft, 'm')}</dd></div>
        <div><dt>Cao độ đáy tàu H − T</dt><dd>{formatMetric(reading.keel, 'm')}</dd></div>
        <div><dt>Cơ sở đáy tại tàu</dt><dd>{reading.bedSource === 'supported' ? 'Có điểm đo gần tuyến' : reading.bedSource === 'interpolated_gap' ? 'Nội suy qua đoạn thiếu' : reading.bedSource === 'edge_assumption' ? 'Giả định theo điểm gần nhất' : 'Thiếu dữ liệu'}</dd></div>
        <div><dt>UKC tĩnh tại tâm</dt><dd>{formatMetric(reading.centerUkc, 'm')}</dd></div>
        <div className={`sim-section-result ${ukcStatus}`}><dt>UKC tĩnh nhỏ nhất {model.corridorMatched ? 'trong vệt thân tàu' : model.surveyed ? 'dưới thân' : 'dọc thân'}</dt><dd>{formatMetric(reading.ukc, 'm')}</dd></div>
        <div><dt>UKC yêu cầu</dt><dd>{formatMetric(requiredUKC, 'm')}</dd></div>
      </dl>
      {model.height === null && <p className="sim-section-provenance">Phần nổi dựng minh họa ở ngoài vùng qua cầu.</p>}
      {model.fillBedGaps && <p className="sim-section-provenance">Đã nối đáy cho kịch bản hiển thị. UKC tại phần giả định không thay thế đánh giá hành trình từ dữ liệu đo. Đường vàng nét đứt là điểm cạn lân cận được dùng kiểm tra khoảng hở.</p>}
      <p className="sim-section-provenance">{model.corridorMatched ? `Đáy TIN từ điểm đo ${profile?.sampledBed?.surveyYear ?? ''}, ghép theo bề ngang tàu ${profile?.sampledBed?.vesselWidthM} m. Cao độ khống chế lấy trên toàn dải, có kiểm tra chiều dài thân tàu.` : model.sampled ? `Điểm đo ${profile?.sampledBed?.surveyYear ?? ''} · ${profile?.sampledBed?.source ?? 'nguồn chưa đọc được'}. Đường nối chỉ nội suy giữa mẫu có hỗ trợ, không mô tả toàn bề ngang.` : model.surveyed ? `Đáy khảo sát · ${profile?.bed?.source}` : 'Đáy giả định · kiểm tra dọc tim luồng'}. UKC tĩnh theo D − T. UKC đánh giá hành trình có tính squat.</p>
      {firstContact && <button className="sim-section-seek danger" type="button" onClick={() => onSeek(firstContact.elapsed)}>
        <TriangleAlert size={15} />{contactLabel(firstContact)} · {contactTime(model, firstContact.elapsed)}
      </button>}
    </section>
    {assessment && segment && <section className="sim-panel sim-section-metrics" aria-label="Đánh giá đoạn đang đi qua">
      <div className="sim-panel-heading"><h3>Đánh giá đoạn hành trình</h3><span className={`sim-condition-pill ${CONDITION_META[segment.status].className}`}>{CONDITION_META[segment.status].label}</span></div>
      <p className="sim-section-provenance">Km {assessment.from.toFixed(2)}–{assessment.to.toFixed(2)} · đánh giá cả đoạn trong thời gian tàu đi qua.</p>
      <dl>
        <div><dt>Cận dưới mực nước thấp nhất</dt><dd>{formatMetric(segment.assessmentWaterLevelM ?? null, 'm')}</dd></div>
        <div><dt>Đáy cao nhất dùng đánh giá đoạn</dt><dd>{formatMetric(segment.channelBedElevationM, 'm')}</dd></div>
        <div><dt>Mớn nước</dt><dd>{formatMetric(segment.draftM, 'm')}</dd></div>
        <div><dt>Squat tại {segment.recommendedSpeedKmh} km/h</dt><dd>{formatMetric(segment.squatM, 'm')}</dd></div>
        <div><dt>UKC đánh giá đoạn (đã trừ squat)</dt><dd>{formatMetric(segment.ukcM, 'm')}</dd></div>
        <div><dt>UKC yêu cầu</dt><dd>{formatMetric(segment.requiredUKCM, 'm')}</dd></div>
      </dl>
      <p className="sim-condition-reason">{segment.reason}</p>
      <p className="sim-section-provenance">UKC đánh giá = cận dưới mực nước − cao độ đáy đánh giá − mớn nước − squat. UKC tĩnh tại tàu ở trên chỉ phản ánh vị trí đang xem.</p>
    </section>}
    <section className="sim-panel sim-section-metrics" aria-label="Tĩnh không tại thời điểm xem">
      <div className="sim-panel-heading"><h3>{passage?.bridge.name ?? 'Tĩnh không cầu'}</h3>{passage && <span className="sim-section-state">{passage.bridge.assumed ? 'Hình học giả lập' : 'Hình học cầu'}</span>}</div>
      <dl>
        <div><dt>Chiều cao phần nổi tàu</dt><dd>{formatMetric(model.height, 'm')}</dd></div>
        {passage && <>
          <div><dt>Lý trình cầu</dt><dd>{passage.bridge.chainageKm.toFixed(3)} km</dd></div>
          <div><dt>Bề rộng khoang</dt><dd>{formatMetric(passage.bridge.spanWidthM, 'm')}</dd></div>
          <div><dt>Cao độ đáy kết cấu</dt><dd>{formatMetric(passage.bridge.soffitElevationM, 'm')}</dd></div>
          <div><dt>Cao độ đáy luồng tại cầu</dt><dd>{formatMetric(model.bed(passage.bridge.chainageKm), 'm')}</dd></div>
          <div><dt>Mực nước {crossing ? 'lúc đang xem' : 'khi đến cầu'}</dt><dd>{formatMetric(passage.stage, 'm')}</dd></div>
          <div><dt>Tĩnh không khả dụng</dt><dd>{formatMetric(passage.available, 'm')}</dd></div>
          <div><dt>Khoảng hở trên đỉnh tàu</dt><dd>{formatMetric(passage.gap, 'm')}</dd></div>
          <div><dt>Ngưỡng hở trên đỉnh</dt><dd>{formatMetric(passage.bridge.minimumAirGapM, 'm')}</dd></div>
        </>}
      </dl>
      <p className="sim-section-provenance">{profile ? `Hệ cao độ nước ${profile.waterDatum} · ${profile.waterDatumSource}` : 'Chưa có hồ sơ hệ cao độ chung.'}</p>
      {profile?.vesselHeight && <p className="sim-section-provenance">Nguồn chiều cao tàu {profile.vesselHeight.source}</p>}
      <p className="sim-section-provenance">{passage ? `Nguồn ${passage.bridge.source}. ${passage.arrival === null ? '' : `Dự kiến đến ${contactTime(model, passage.arrival)}.`}`
        : model.bridges.length ? 'Đã qua các cầu có hồ sơ.' : 'Chưa có số liệu đáy kết cấu cầu cùng hệ cao độ.'}</p>
      {model.mismatchedDatum && <p className="sim-section-provenance">Có dữ liệu bị loại vì khác hệ cao độ nước.</p>}
      {passage?.sideImpact && <p className="sim-section-provenance">Mạn tàu chạm hoặc vượt giới hạn bề rộng khoang.</p>}
      {result.longitudinalProfileIssue && <p className="sim-section-provenance">{result.longitudinalProfileIssue}</p>}
      {passage?.arrival != null && !crossing && <button className="sim-section-seek" type="button" onClick={() => { onCloseVessel(); onSeek(passage.arrival!); }}>Xem mặt cắt tại cầu</button>}
    </section>
  </>;
}
