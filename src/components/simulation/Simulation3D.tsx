import { Component, Suspense, useCallback, useMemo, useState, type ReactNode } from 'react';
import { Canvas } from '@react-three/fiber';
import { Camera, Crosshair, Layers, LocateFixed, Map as MapIcon, Radio, Ship, TriangleAlert } from 'lucide-react';
import type { Station } from '../../services/api';
import { formatMetric, formatSimulationTime } from '../../services/simulationApi';
import type { CurrentSimulationState, EvaluatedSimulationNode, NavigationBridge, SimulationResult, SimulationSegment, WaterSample } from '../../types/simulation';
import { createRiverLayout, hasCoordinates } from './geometry';
import type { WaterwayPort } from './RiverLandmarks';
import { RiverScene, type CameraMode, type CameraRequest } from './RiverScene';
import { StationDetails } from './StationDetails';
import { CONDITION_META } from './simulationStatus';

interface Simulation3DProps {
  focusBridge?: NavigationBridge;
  onClearBridge: () => void;
  result: SimulationResult;
  state: CurrentSimulationState;
  samples: WaterSample[];
  times: number[];
  stations: Station[];
  stationLoadFailed: boolean;
  ports: WaterwayPort[];
  elapsedMinutes: number;
  playing: boolean;
  selectedNodeId: string | null;
  selectedSegmentId: string | null;
  onSelectNode: (node: EvaluatedSimulationNode) => void;
  onSelectSegment: (segment: SimulationSegment) => void;
  onSelectVessel: () => void;
}

export class WebGLBoundary extends Component<{ children: ReactNode; fallback: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? this.props.fallback : this.props.children; }
}

const CAMERA_MODES = [
  { mode: 'overview', label: 'Toàn tuyến', icon: MapIcon },
  { mode: 'top', label: 'Nhìn từ trên', icon: Crosshair },
  { mode: 'follow', label: 'Theo tàu', icon: LocateFixed },
] as const;

export function Simulation3D({ result, state, samples, times, stations, stationLoadFailed, ports, elapsedMinutes, playing, focusBridge, onClearBridge,
  selectedNodeId, selectedSegmentId, onSelectNode, onSelectSegment, onSelectVessel }: Simulation3DProps) {
  const [request, setRequest] = useState<CameraRequest>({ mode: 'overview' });
  const [hovered, setHovered] = useState<SimulationSegment | null>(null);
  const [stationId, setStationId] = useState<string | null>(null);
  const [chartOpen, setChartOpen] = useState(false);
  const [reduced, setReduced] = useState(true);
  const [contextLost, setContextLost] = useState(false);
  const [retryCount, setRetryCount] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const validStations = useMemo(() => stations.filter((station) => hasCoordinates(station.latitude, station.longitude)), [stations]);
  const route = result.route;
  const layout = useMemo(() => {
    if (route.nodes.length < 2 || !(route.totalLengthKm > 0)
        || route.nodes.some((node, index) => !hasCoordinates(node.latitude, node.longitude)
          || (index > 0 && node.distanceFromStartKm <= route.nodes[index - 1].distanceFromStartKm))) return null;
    const first = route.nodes[0];
    const last = route.nodes[route.nodes.length - 1];
    return first.latitude === last.latitude && first.longitude === last.longitude ? null
      : createRiverLayout(route.nodes, route.bathymetrySource === 'SURVEY_POINTS' ? route : undefined);
  }, [route]);
  const station = validStations.find((item) => item.id === stationId) ?? null;
  const selectView = (mode: CameraMode) => { onClearBridge(); setRequest({ mode }); };
  const selectStation = (item: Station) => {
    if (item.id !== stationId) setChartOpen(false);
    setStationId(item.id);
    selectView('station');
  };
  const closeStation = () => { setStationId(null); setChartOpen(false); };
  const onContextLost = useCallback(() => setContextLost(true), []);
  const restart = () => { setContextLost(false); setRetryCount((value) => value + 1); setLoaded(false); };
  const stationPopup = station && <StationDetails key={station.id} station={station} times={times} result={result}
    simulationTime={state.simulationTime} chartOpen={chartOpen} onToggleChart={() => setChartOpen((open) => !open)} onClose={closeStation} />;
  const hasForecast = samples.some(([level]) => level !== null);
  const completeForecast = samples.every(([level]) => level !== null);
  const fallback = <div className="sim-scene-fallback">
    <TriangleAlert size={26} />
    <h3>{layout ? 'Không thể hiển thị WebGL' : 'Thiếu tọa độ tuyến hợp lệ'}</h3>
    <p>Bạn có thể chọn đoạn tuyến, trạm hoặc tàu để xem dữ liệu mô phỏng.</p>
    <div className="sim-fallback-options">
      <label><span>Đoạn tuyến</span><select value={selectedSegmentId ?? ''}
        onChange={(event) => { const segment = result.segments.find((item) => item.id === event.target.value); if (segment) onSelectSegment(segment); }}>
        <option value="">Chọn đoạn</option>
        {result.segments.map((segment) => <option value={segment.id} key={segment.id}>{segment.name}</option>)}
      </select></label>
      <button className="btn-secondary" type="button" onClick={onSelectVessel}>Thông tin tàu</button>
      {layout && <button className="btn-secondary" type="button" onClick={restart}>Thử lại 3D</button>}
    </div>
    {stationPopup}
  </div>;

  return <section className="sim-scene-shell" aria-label="Mô hình 3D tuyến sông">
    <div className="sim-scene-toolbar">
      <div className="sim-camera-controls" aria-label="Điều khiển camera">
        {CAMERA_MODES.map(({ mode, label, icon: Icon }) => <button key={mode} type="button" aria-pressed={!focusBridge && request.mode === mode}
          className={!focusBridge && request.mode === mode ? 'is-active' : ''} onClick={() => selectView(mode)}><Icon size={15} />{label}</button>)}
        <button type="button" onClick={() => selectView('overview')} aria-label="Đặt lại camera" title="Đặt lại camera"><Camera size={16} /></button>
        <button type="button" onClick={() => setReduced(!reduced)} aria-pressed={reduced} title="Giảm đổ bóng, mật độ cây và hiệu ứng gợn nước"><Layers size={15} />{reduced ? 'Đồ họa nhẹ' : 'Đồ họa chuẩn'}</button>
      </div>
      <div className="sim-camera-controls sim-station-controls">
        <label><Radio size={15} /><select aria-label="Quan sát trạm thủy văn" value={stationId ?? ''}
          onChange={(event) => {
            const selected = validStations.find((item) => item.id === event.target.value);
            if (selected) selectStation(selected);
            else closeStation();
          }}>
          <option value="">{stationLoadFailed ? 'Lỗi tải trạm' : stations.length === 0 ? 'Chưa có trạm' : 'Quan sát trạm'}</option>
          {stations.map((item) => hasCoordinates(item.latitude, item.longitude)
            ? <option key={item.id} value={item.id}>{item.name}</option>
            : <option key={item.id} disabled>{item.name} · thiếu tọa độ</option>)}
        </select></label>
        <button type="button" onClick={onSelectVessel} aria-label="Thông tin tàu" title="Thông tin tàu"><Ship size={16} /></button>
      </div>
    </div>
    <div className="sim-scene-canvas" style={{ cursor: hovered ? 'pointer' : 'grab' }}>
      {!layout || contextLost ? fallback : <WebGLBoundary key={retryCount} fallback={fallback}>
        {!loaded && <div className="sim-canvas-loading" role="status">Đang tải cảnh 3D…</div>}
        <Canvas camera={{ position: [3, 74, 106], fov: 43, far: 430 }} dpr={reduced ? 1 : [1, 1.45]}
          frameloop={reduced ? 'demand' : 'always'} shadows={reduced ? false : 'percentage'} gl={{ antialias: !reduced, powerPreference: reduced ? 'low-power' : 'default' }}
          onCreated={() => setLoaded(true)} fallback={fallback}>
          <Suspense fallback={null}>
            <RiverScene layout={layout} result={result} samples={samples} stations={validStations} ports={ports} selectedStation={station} focusBridge={focusBridge}
              stationPopup={stationPopup} routeProgress={state.routeProgress} elapsedMinutes={elapsedMinutes} playing={playing}
              currentSegmentId={state.segment?.id ?? null} selectedNodeId={selectedNodeId} selectedSegmentId={selectedSegmentId}
              cameraRequest={request} reduced={reduced} onSelectNode={onSelectNode} onSelectSegment={onSelectSegment}
              onHoverSegment={setHovered} onSelectStation={selectStation} onSelectVessel={onSelectVessel} onContextLost={onContextLost} />
          </Suspense>
        </Canvas>
      </WebGLBoundary>}
    </div>
    <div className="sim-scene-readout">
      <time dateTime={state.simulationTime}>{formatSimulationTime(state.simulationTime)}</time>
      <strong>{formatMetric(state.waterLevelM, 'm')}</strong>
      <span>{hasForecast ? completeForecast ? 'Mực nước dự báo' : 'Dự báo chỉ phủ một phần tuyến' : 'Mặt nước minh họa · thiếu dự báo'}</span>
    </div>
    <div className="sim-scene-legend">
      <span className="sim-scene-note">{route.surveyIntegration?.available ? 'Tuyến HydroRIVERS · tỷ lệ tàu, cầu và bờ mang tính minh họa · xem tĩnh không theo mét ở mặt cắt' : 'Địa hình minh họa · Vị trí tàu nội suy theo lý trình'}</span>
      <div>{Object.values(CONDITION_META).map(({ color, label }) => <span key={label}><i style={{ backgroundColor: color }} />{label}</span>)}</div>
    </div>
    {hovered && <div className="sim-segment-tooltip"><div>
      <strong>{hovered.name} · {CONDITION_META[hovered.status].label}</strong>
      <small>{hovered.lengthKm.toFixed(1)} km · UKC đánh giá {formatMetric(hovered.ukcM, 'm')}</small>
    </div></div>}
  </section>;
}
