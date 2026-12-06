import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Papa from 'papaparse';
import {
  BrainCircuit,
  ArrowLeft,
  Database,
  Pause,
  PlayCircle,
  RefreshCw,
  Route,
  Ship,
} from 'lucide-react';
import { CurrentSimulationStatePanel } from '../components/simulation/CurrentSimulationState';
import { BridgeChecksPanel } from '../components/simulation/BridgeChecksPanel';
import { ExplanationPanel } from '../components/simulation/ExplanationPanel';
import { JourneySummary } from '../components/simulation/JourneySummary';
import { Longitudinal3D, LongitudinalMetrics } from '../components/simulation/Longitudinal3D';
import { SurveySections } from '../components/simulation/SurveySections';
import { ChannelProfile } from '../components/simulation/ChannelProfile';
import { NodeInfoPanel } from '../components/simulation/NodeInfoPanel';
import { SegmentInfoPanel } from '../components/simulation/SegmentInfoPanel';
import { Simulation3D } from '../components/simulation/Simulation3D';
import { hasCoordinates } from '../components/simulation/geometry';
import type { WaterwayPort } from '../components/simulation/RiverLandmarks';
import { SpeedProfileChart } from '../components/simulation/SpeedProfileChart';
import { SpeedProfileTable } from '../components/simulation/SpeedProfileTable';
import { Timeline } from '../components/simulation/Timeline';
import { UKCProfileChart } from '../components/simulation/UKCProfileChart';
import { VesselInfo } from '../components/simulation/VesselInfo';
import { VesselParametersForm } from '../components/VesselParametersForm';
import { parseVesselParameters, sameVesselParameters, vesselParametersDraft, type VesselParametersDraft } from '../services/vesselParameters';
import { WarningPanel } from '../components/simulation/WarningPanel';
import { WaterLevelChart } from '../components/simulation/WaterLevelChart';
import { useSimulationPlayback } from '../hooks/useSimulationPlayback';
import { formatMetric, formatSimulationTime, parseSimulationDateTime, simulationApi, toSimulationDateTimeInput } from '../services/simulationApi';
import { api, type DecisionRun, type Station, type Vessel } from '../services/api';
import { departureWindow, displayedOption, useSimulatedDepartures, type DepartureScenario } from '../hooks/useSimulatedDepartures';
import { interpolateLevel, playbackTimes, routeWaterAtTime } from '../services/playbackHydrology';
import { createLongitudinalModel } from '../services/longitudinalSimulation';
import { firstSimulationStop, simulationStopDescription } from '../services/simulationSafety';
import { getCurrentSimulationState } from '../services/simulationEngine';
import { landmarksOnSimulationRoute, SIMULATION_ROUTE_ID, SIMULATION_ROUTE_NAME, simulationStations } from '../services/simulationScope';
import { consumeJourneySelection, type JourneySelection } from '../services/journeyNavigation';
import type {
  EvaluatedSimulationNode,
  SimulationConfig,
  SimulationResult,
  SimulationSegment,
} from '../types/simulation';
import './JourneySimulationView.css';

async function loadPorts(): Promise<WaterwayPort[]> {
  const response = await fetch('/map/toa_do_cac_cang_tren_tuyen.csv');
  if (!response.ok) return [];
  return Papa.parse<string[]>(await response.text(), { skipEmptyLines: 'greedy' }).data.slice(1).flatMap(([name, , lat, lon]) => {
    const latitude = Number(lat);
    const longitude = Number(lon);
    return name && lat?.trim() && lon?.trim() && hasCoordinates(latitude, longitude) ? [{ name, latitude, longitude }] : [];
  });
}

const PLAYBACK_STATUS = { READY: 'Sẵn sàng', RUNNING: 'Đang phát', PAUSED: 'Tạm dừng', COMPLETED: 'Đã đến đích', BLOCKED: 'Dừng tại nguy cơ' };

export function JourneySimulationView({ initialScenario, onScenario, onCompared, onCompare, onBack }: {
  initialScenario: DepartureScenario | null;
  onScenario: (scenario: DepartureScenario) => void; onCompared: (run: DecisionRun) => void;
  onCompare: (scenario: DepartureScenario) => void; onBack: () => void;
}) {
  const [savedScenario] = useState(initialScenario);
  const selectionRef = useRef<JourneySelection | null | undefined>(undefined);
  const [config, setConfig] = useState<SimulationConfig | null>(null);
  const [result, setResult] = useState<SimulationResult | null>(null);
  const routeId = SIMULATION_ROUTE_ID;
  const [vesselId, setVesselId] = useState('');
  const [vesselDraft, setVesselDraft] = useState<VesselParametersDraft | null>(null);
  const [forecastRunId, setForecastRunId] = useState('');
  const [departureTime, setDepartureTime] = useState('');
  const [requiredUKC, setRequiredUKC] = useState(0.30);
  const [checkBridges, setCheckBridges] = useState(false);
  const [speedStep, setSpeedStep] = useState(2);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [selectedSegmentId, setSelectedSegmentId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const [reloadCount, setReloadCount] = useState(0);
  const [stations, setStations] = useState<Station[]>([]);
  const [stationLoadFailed, setStationLoadFailed] = useState(false);
  const [ports, setPorts] = useState<WaterwayPort[]>([]);
  const [vesselProfiles, setVesselProfiles] = useState<Vessel[]>([]);
  const [showVessel, setShowVessel] = useState(false);
  const [scene, setScene] = useState<'survey' | 'section' | 'panorama'>('section');
  const [focusBridgeId, setFocusBridgeId] = useState<string | null>(null);
  const fillBedGaps = result?.configuration.fillBedGaps === true;
  const [retryComparison, setRetryComparison] = useState(0);
  const scenario = useMemo(() => result ? {
    routeId: result.route.id, vesselId: result.vessel.id, departureTime: result.departureTime,
    forecastRunId: result.forecastRun.id, configuration: result.configuration, contextVersion: result.contextVersion,
    vesselParameters: result.vesselParameters,
    forecastStart: result.forecastRun.forecastStartTime, forecastEnd: result.forecastRun.forecastEndTime,
  } : null, [result]);
  useEffect(() => { if (scenario) onScenario(scenario); }, [scenario, onScenario]);
  const comparison = useSimulatedDepartures(scenario && result?.forecastRun.available ? departureWindow(scenario) : null, retryComparison);
  useEffect(() => { if (comparison.result) onCompared(comparison.result); }, [comparison.result, onCompared]);
  const [stopOnContact, setStopOnContact] = useState(true);
  const times = useMemo(() => playbackTimes(result?.playbackHydrology), [result?.playbackHydrology]);
  const sectionModel = useMemo(() => result?.nodes.length ? createLongitudinalModel(result, times, { fillBedGaps }) : null, [result, times, fillBedGaps]);
  const firstContact = useMemo(() => sectionModel?.firstContact() ?? null, [sectionModel]);
  const safetyStop = useMemo(() => result ? firstSimulationStop(result, firstContact) : null, [result, firstContact]);
  const playback = useSimulationPlayback(result?.totalTravelTimeMinutes ?? 0, stopOnContact ? safetyStop?.elapsed ?? null : null);
  const resetPlayback = playback.reset;

  const applyResult = useCallback((next: SimulationResult) => {
    setResult(next);
    setCheckBridges(next.configuration.checkBridges === true);
    setForecastRunId(next.forecastRun.id);
    const adjusted = next.segments.find((segment) => segment.speedAdjusted);
    setSelectedSegmentId(adjusted?.id ?? null);
    setSelectedNodeId(adjusted ? null : next.nodes[0]?.nodeId ?? null);
    setShowVessel(false);
    resetPlayback();
  }, [resetPlayback]);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const nextConfig = await simulationApi.getConfig();
        if (cancelled) return;
        if (!nextConfig.routes.some((route) => route.id === SIMULATION_ROUTE_ID)) {
          throw new Error(`Chưa có cấu hình tuyến ${SIMULATION_ROUTE_NAME}.`);
        }
        setConfig(nextConfig);
        if (selectionRef.current === undefined) selectionRef.current = consumeJourneySelection();
        const selection = selectionRef.current;
        const initialRequest = selection?.routeId === SIMULATION_ROUTE_ID ? {
          ...selection,
          pinForecast: true,
          configuration: { ...nextConfig.defaults.configuration, requiredUKC: selection.requiredUKC,
            checkBridges: selection.checkBridges ?? false,
            fillBedGaps: selection.fillBedGaps ?? false, speedStep: selection.speedStep ?? nextConfig.defaults.configuration.speedStep },
        } : { ...(savedScenario ?? nextConfig.defaults), routeId: SIMULATION_ROUTE_ID,
          pinForecast: !!savedScenario?.forecastRunId };
        if (selection && selection.routeId !== SIMULATION_ROUTE_ID) {
          setError(`Phương án đã chọn không thuộc tuyến ${SIMULATION_ROUTE_NAME}. Đã mở tuyến mô phỏng này với cấu hình mặc định.`);
        }
        setVesselId(initialRequest.vesselId);
        setVesselDraft(initialRequest.vesselParameters ? vesselParametersDraft(initialRequest.vesselParameters) : null);
        setForecastRunId(initialRequest.forecastRunId);
        setRequiredUKC(initialRequest.configuration.requiredUKC);
        setCheckBridges(initialRequest.configuration.checkBridges === true);
        setSpeedStep(initialRequest.configuration.speedStep);
        setDepartureTime(toSimulationDateTimeInput(initialRequest.departureTime));
        const initialResult = await simulationApi.run(initialRequest);
        if (!cancelled) applyResult(initialResult);
      } catch (reason) {
        if (!cancelled) setError(reason instanceof Error ? reason.message : 'Không tải được dữ liệu mô phỏng');
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void load();
    return () => { cancelled = true; };
  }, [applyResult, reloadCount, savedScenario]);

  useEffect(() => {
    let cancelled = false;
    void api.stations().then((rows) => { if (!cancelled) setStations(simulationStations(rows)); },
      () => { if (!cancelled) setStationLoadFailed(true); });
    void api.vessels().then((rows) => { if (!cancelled) setVesselProfiles(rows); }).catch(() => undefined);
    void loadPorts().then((rows) => { if (!cancelled) setPorts(rows); }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [reloadCount]);

  const runSimulation = async () => {
    const departure = parseSimulationDateTime(departureTime);
    if (!config || !routeId || !vesselId || !Number.isFinite(departure)) return;
    let vesselParameters;
    try {
      vesselParameters = parseVesselParameters(vesselDraft);
      if (!Number.isFinite(requiredUKC) || requiredUKC < 0.05 || requiredUKC > 2) throw new Error('UKC yêu cầu phải từ 0,05 đến 2 m.');
    } catch (reason) { setError((reason as Error).message); return; }
    setRunning(true);
    setError('');
    try {
      const next = await simulationApi.run({
        routeId,
        vesselId,
        vesselParameters,
        departureTime: new Date(departure).toISOString(),
        forecastRunId,
        pinForecast: !!forecastRunId,
        configuration: {
          ...config.defaults.configuration,
          requiredUKC, fillBedGaps, speedStep, checkBridges,
        },
      });
      applyResult(next);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Không thể chạy kịch bản mô phỏng');
    } finally {
      setRunning(false);
    }
  };

  const refreshForecast = async () => {
    const departure = parseSimulationDateTime(departureTime);
    if (!Number.isFinite(departure)) return;
    let vesselParameters;
    try { vesselParameters = parseVesselParameters(vesselDraft); }
    catch (reason) { setError((reason as Error).message); return; }
    if (departure < Date.now()) { await runSimulation(); return; }
    setRunning(true);
    setError('');
    try {
      const pipeline = await simulationApi.refreshForecast();
      const nextConfig = await simulationApi.getConfig();
      setConfig(nextConfig);
      setForecastRunId(nextConfig.defaults.forecastRunId);
      const next = await simulationApi.run({
        ...nextConfig.defaults, routeId, vesselId, departureTime: new Date(departure).toISOString(),
        vesselParameters,
        configuration: { ...nextConfig.defaults.configuration, requiredUKC, fillBedGaps, speedStep, checkBridges },
      });
      applyResult(next);
      if (pipeline.status !== 'completed') setError(pipeline.error_message ?? 'Pipeline chưa tạo được dự báo đầy đủ.');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Không cập nhật được dự báo');
    } finally { setRunning(false); }
  };

  const selectedNode = useMemo(
    () => result?.nodes.find((node) => node.nodeId === selectedNodeId) ?? null,
    [result, selectedNodeId],
  );
  const selectedSegment = useMemo(
    () => result?.segments.find((segment) => segment.id === selectedSegmentId) ?? null,
    [result, selectedSegmentId],
  );
  const currentTime = result ? new Date(Date.parse(result.departureTime) + playback.elapsedMinutes * 60_000).toISOString() : null;
  const samples = useMemo(() => result && currentTime ? routeWaterAtTime(result, times, currentTime) : [], [result, times, currentTime]);
  const routePorts = useMemo(() => result ? landmarksOnSimulationRoute(ports, result.route) : [], [ports, result]);
  const currentState = useMemo(() => result?.nodes.length ? getCurrentSimulationState(result, playback.elapsedMinutes, samples) : null,
    [result, playback.elapsedMinutes, samples]);
  const explanationSegment = selectedSegment?.speedAdjusted
    ? selectedSegment
    : result?.segments.find((segment) => segment.speedAdjusted) ?? null;
  const playbackBlocked = stopOnContact && safetyStop !== null && playback.elapsedMinutes >= safetyStop.elapsed;
  const playbackStatus = playbackBlocked ? 'BLOCKED' : playback.progress >= 1
    ? 'COMPLETED'
    : playback.isPlaying ? 'RUNNING' : playback.elapsedMinutes > 0 ? 'PAUSED' : 'READY';

  const selectNode = (node: EvaluatedSimulationNode) => {
    setShowVessel(false);
    setSelectedNodeId(node.nodeId);
    setSelectedSegmentId(null);
  };
  const selectSegment = (segment: SimulationSegment) => {
    setShowVessel(false);
    setSelectedSegmentId(segment.id);
    setSelectedNodeId(null);
  };
  const selectSegmentById = (segmentId: string) => {
    const segment = result?.segments.find((item) => item.id === segmentId);
    if (!result || !segment) return;
    selectSegment(segment);
    if (scene !== 'panorama') {
      const startNode = result.nodes.find((item) => item.nodeId === segment.startNodeId);
      if (startNode) { playback.pause(); playback.seek(startNode.cumulativeTravelTimeMinutes / result.totalTravelTimeMinutes); }
    }
  };

  if (loading) {
    return (
      <div className="page-container simulation-page">
        <button type="button" className="btn-secondary" onClick={onBack}><ArrowLeft size={16} /> Quay lại đề xuất</button>
        <div className="sim-loading-state"><div className="sim-loader" /><strong>Đang khởi tạo mô phỏng…</strong><span>Nạp dự báo model, hình học tuyến, dữ liệu đáy và hồ sơ phương tiện.</span></div>
      </div>
    );
  }

  if (!config || !result || !currentState) {
    return (
      <div className="page-container simulation-page">
        <button type="button" className="btn-secondary" onClick={onBack}><ArrowLeft size={16} /> Quay lại đề xuất</button>
        <div className="sim-empty-state"><Route size={30} /><h2>Chưa thể khởi tạo mô phỏng</h2><p>{error || 'Chưa có dữ liệu tuyến hoặc phương tiện hợp lệ.'}</p><button className="btn-primary" type="button" onClick={() => { setLoading(true); setError(''); setStationLoadFailed(false); setReloadCount((count) => count + 1); }}><RefreshCw size={16} /> Thử tải lại</button></div>
      </div>
    );
  }

  const recommended = displayedOption(comparison.result);
  const parametersChanged = !sameVesselParameters(vesselDraft, result.vesselParameters);
  const inputsChanged = result.vessel.id !== vesselId || toSimulationDateTimeInput(result.departureTime) !== departureTime
    || result.configuration.requiredUKC !== requiredUKC || checkBridges !== !!result.configuration.checkBridges || parametersChanged;
  const toggleBedGaps = async (enabled: boolean) => {
    if (!scenario) return;
    playback.pause();
    setRunning(true);
    setError('');
    try {
      const next = await simulationApi.run({ ...scenario, contextVersion: undefined, pinForecast: true,
        configuration: { ...scenario.configuration, fillBedGaps: enabled } });
      applyResult(next);
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Không cập nhật được kịch bản đáy.'); }
    finally { setRunning(false); }
  };
  const levelAtNode = (id: string) => samples[result.route.nodes.findIndex((node) => node.id === id)]?.[0] ?? null;
  const selectedSegmentWater = selectedSegment ? interpolateLevel(levelAtNode(selectedSegment.startNodeId), levelAtNode(selectedSegment.endNodeId), 0.5) : null;
  const profile = result.vesselParameters ? undefined : vesselProfiles.find((vessel) => vessel.id === result.vessel.id);
  const reading = scene !== 'panorama' ? sectionModel?.at(playback.elapsedMinutes) : null;
  const focusBridge = sectionModel?.bridges.find(bridge => bridge.id === focusBridgeId);
  const seekSection = (elapsed: number) => { setFocusBridgeId(null); playback.pause(); playback.seek(elapsed / result.totalTravelTimeMinutes); };

  return (
    <div className="page-container simulation-page">
      <div className="button-row">
        <button type="button" className="btn-secondary" onClick={onBack}><ArrowLeft size={16} /> Quay lại đề xuất</button>
        <button type="button" className="btn-secondary" disabled={running || inputsChanged || !scenario}
          onClick={() => { if (scenario) onCompare(scenario); }}>Đề xuất cho kịch bản này</button>
      </div>
      <header className="sim-page-header">
        <div className="sim-title-block">
          <div className="sim-title-icon"><Ship size={22} /></div>
          <div>
            <div className="sim-title-row"><h2>V_DOPS <span>{scene === 'survey' ? 'Mặt cắt từ điểm đo' : scene === 'section' ? 'Thuyền chạy trên mặt cắt sông' : 'Phối cảnh tuyến sông'}</span></h2></div>
            <p>{SIMULATION_ROUTE_NAME} · {result.route.river}</p>
          </div>
        </div>
        <div className="sim-header-model"><BrainCircuit size={20} /><div><small>Mô hình dự báo</small><strong>{result.forecastRun.modelName}{result.forecastRun.modelVersion ? ` · ${result.forecastRun.modelVersion}` : ''}</strong></div>
          <span className={`sim-forecast-status ${result.forecastRun.available ? 'available' : ''}`}>{result.forecastRun.available ? 'Có dự báo' : 'Thiếu dự báo'}</span></div>
        <div className={`sim-run-status is-${playbackStatus.toLowerCase()}`}><i /> {PLAYBACK_STATUS[playbackStatus]} <time dateTime={currentState.simulationTime}>{formatSimulationTime(currentState.simulationTime)}</time></div>
      </header>

      <section className="sim-config-bar" aria-label="Cấu hình mô phỏng">
        <label><span>Tuyến mô phỏng cố định</span><input type="text" value={SIMULATION_ROUTE_NAME} readOnly aria-label="Tuyến mô phỏng Châu Đốc đến Cần Thơ" /></label>
        <label><span>Phương tiện</span><select value={vesselId} disabled={running} onChange={(event) => { setVesselId(event.target.value); setVesselDraft(null); setRequiredUKC(config.vessels.find((v) => v.id === event.target.value)?.requiredUKCM ?? 0.3); }}>{config.vessels.map((vessel) => <option key={vessel.id} value={vessel.id}>{vessel.name}</option>)}</select></label>
        <label><span>Khởi hành (UTC+7)</span><input type="datetime-local" value={departureTime} onChange={(event) => { setDepartureTime(event.target.value); setForecastRunId(''); }} /></label>
        <label className="sim-small-input"><span>UKC yêu cầu (m)</span><input type="number" min="0.05" max="2" step="0.05" value={requiredUKC} onChange={(event) => setRequiredUKC(Number(event.target.value))} /></label>
        <button type="button" onClick={() => void runSimulation()} disabled={running || !departureTime || requiredUKC < 0.05 || requiredUKC > 2}><PlayCircle size={17} /> {running ? 'Đang tính lại…' : 'Chạy mô phỏng'}</button>
        <button type="button" onClick={() => void refreshForecast()} disabled={running || !departureTime || requiredUKC < 0.05 || requiredUKC > 2}><RefreshCw size={17} /> Cập nhật dự báo</button>
      </section>
      <VesselParametersForm vessel={config.vessels.find(v => v.id === vesselId)} value={vesselDraft} onChange={setVesselDraft} disabled={running} />

      {error && <div className="sim-error-banner">{error}</div>}
      {result.forecastRun.mode === 'HISTORICAL' && <div className="sim-data-notice">Tái dựng lịch sử bằng model hiện tại. Dữ liệu đầu vào kết thúc tại {result.forecastRun.referenceTime ? new Date(result.forecastRun.referenceTime).toLocaleString('vi-VN') : '—'}, trước giờ khởi hành; không phải dự báo được phát hành trong quá khứ.</div>}
      {result.forecastIssue && <div className="sim-error-banner">{result.forecastIssue}</div>}
      {result.route.surveyIntegration && <section className="sim-survey-source" aria-label="Nguồn tuyến và đáy khảo sát">
        <div><strong>{result.route.surveyIntegration.available ? 'Đã nối dữ liệu tuyến và đáy' : 'Chưa đọc được dữ liệu khảo sát'}</strong><span>{result.route.surveyIntegration.available ? `Đo đáy ${result.route.surveyIntegration.surveyYear} · ${result.route.surveyIntegration.datum}` : 'Chưa sử dụng được nguồn đã chọn'}</span></div>
        <div><strong>{result.totalDistanceKm.toFixed(1)} km</strong><span>{result.route.surveyIntegration.available ? 'Tuyến tham chiếu HydroRIVERS' : 'Hình tuyến giả định để xem cảnh'}</span></div>
        <div><strong>{result.route.surveyIntegration.coveragePercent.toFixed(1)}% lý trình</strong><span>{result.route.surveyIntegration.supportedSampleCount}/{result.route.surveyIntegration.sampleCount} {result.route.surveyIntegration.bedMatchingMethod === 'VESSEL_CORRIDOR_TIN' ? 'ô vệt chạy được điểm đo hỗ trợ' : 'mẫu có điểm đo gần'}</span></div>
        <div><strong>{result.route.surveyIntegration.datumAligned ? 'Đã khai báo chuyển mốc' : result.route.surveyIntegration.datumReferenceStationCount
          ? `Đã đối chiếu ${result.route.surveyIntegration.datumReferenceStationCount}/${result.route.surveyIntegration.datumRequiredStationCount} mốc trạm` : 'Chưa đồng nhất mốc nước'}</strong><span>{result.route.surveyIntegration.assessmentEligible ? 'Đủ mẫu cho đánh giá nghiên cứu' : 'Độ sâu / UKC còn thiếu cơ sở'}</span></div>
        <p>{result.route.surveyIntegration.issue} Điểm đo cũ và tuyến tham chiếu phục vụ nghiên cứu. {fillBedGaps ? 'Mô phỏng và đề xuất dùng đáy nội suy ở đoạn thiếu khi đã đồng nhất mốc cao độ.' : 'Kịch bản giữ khoảng trống ở đoạn thiếu điểm đo.'}
          {result.route.surveyIntegration.sourceUrl && <> <a href={result.route.surveyIntegration.sourceUrl} target="_blank" rel="noreferrer">Nguồn đáy</a></>}
          {result.route.surveyIntegration.geometrySourceUrl && <> · <a href={result.route.surveyIntegration.geometrySourceUrl} target="_blank" rel="noreferrer">Nguồn tuyến</a></>}
        </p>
      </section>}
      {inputsChanged && <div className="sim-data-notice" role="status">Tham số đã thay đổi. Chạy lại mô phỏng để cập nhật kết quả đang xem và đề xuất cho kịch bản mới.</div>}

      <div className="sim-scene-modes" aria-label="Chọn chế độ mô phỏng">
        <button type="button" aria-pressed={scene === 'section'} onClick={() => { playback.pause(); setScene('section'); }}><Ship size={16} /> Thuyền trên mặt cắt</button>
        <button type="button" aria-pressed={scene === 'survey'} onClick={() => { playback.pause(); setScene('survey'); }}>Mặt cắt đầy đủ</button>
        <button type="button" aria-pressed={scene === 'panorama'} onClick={() => { playback.pause(); setScene('panorama'); }}>Phối cảnh tuyến sông</button>
        <button type="button" className="sim-scene-play" disabled={result.totalTravelTimeMinutes <= 0 || playbackBlocked}
          title={playbackBlocked ? 'Tua về trước điểm dừng hoặc bỏ chọn dừng tại nguy cơ để tiếp tục xem kịch bản' : undefined}
          onClick={playback.isPlaying ? playback.pause : playback.play}>
          {playback.isPlaying ? <Pause size={16} /> : <PlayCircle size={16} />}{playback.isPlaying ? 'Tạm dừng hành trình' : 'Phát hành trình'}
        </button>
      </div>
      <div className="sim-cutaway-options">
        {!!sectionModel?.bridges.length && <div className="sim-bridge-navigation" role="group" aria-label="Cầu trên tuyến">
          <strong>Xem cầu</strong>{sectionModel.bridges.map(bridge => <button type="button" key={bridge.id}
            aria-pressed={focusBridge?.id === bridge.id} onClick={event => {
              playback.pause();
              setFocusBridgeId(bridge.id);
              event.currentTarget.parentElement?.scrollIntoView({block: 'start', behavior: 'instant'});
            }}>
            {bridge.name} · km {bridge.chainageKm.toFixed(3)}</button>)}
          {focusBridge && <button type="button" onClick={() => setFocusBridgeId(null)}>Rời góc nhìn cầu</button>}
        </div>}
        <label><input type="checkbox" checked={fillBedGaps} disabled={running || inputsChanged} onChange={e => void toggleBedGaps(e.target.checked)} /> Nội suy đáy ở đoạn thiếu</label>
        <label><input type="checkbox" checked={checkBridges} disabled={running} onChange={e => { playback.pause(); setCheckBridges(e.target.checked); }} /> Tính tĩnh không cầu giả lập</label>
        <label><input type="checkbox" checked={stopOnContact} onChange={e=>setStopOnContact(e.target.checked)} /> Dừng khi thiếu UKC / chạm đáy / va cầu</label>
        <span>Đáy tàu = mực nước − mớn nước · đỏ: mắc cạn · vàng: dưới ngưỡng UKC</span>
        {sectionModel && sectionModel.totalBedCount > 0 && <span>{sectionModel.supportedBedCount}/{sectionModel.totalBedCount} {sectionModel.corridorMatched ? 'ô vệt chạy được điểm đo hỗ trợ' : 'mẫu gốc có điểm đo gần tuyến'}{fillBedGaps && sectionModel.supportedBedCount > 0 ? ` · đã nối ${sectionModel.totalBedCount-sectionModel.supportedBedCount} ô thiếu cho mô phỏng` : ''}</span>}
      </div>
      {playbackBlocked && safetyStop && <div className="sim-data-notice sim-safety-stop" role="status">
        <strong>{simulationStopDescription(safetyStop)}</strong>
        <span>Tua về trước để phát lại. Bỏ chọn “Dừng khi thiếu UKC / chạm đáy / va cầu” nếu muốn xem tiếp phần còn lại của kịch bản.</span>
      </div>}

      <main className={`sim-workspace${scene !== 'panorama' ? ' is-section' : ''}`}>
        {sectionModel && reading ? <div className="sim-cutaway-scene"><Longitudinal3D key={scene} model={sectionModel} reading={reading} result={result} elapsed={playback.elapsedMinutes}
          focusKm={focusBridge?.chainageKm} fullSection={scene === 'survey'}
          firstContact={firstContact} onVesselSelect={() => setShowVessel(true)} />
          {scene === 'survey' ? <SurveySections model={sectionModel} reading={reading} onSeek={seekSection} elapsed={playback.elapsedMinutes} focusKm={focusBridge?.chainageKm} />
            : <ChannelProfile model={sectionModel} elapsed={playback.elapsedMinutes} onSeek={seekSection} />}</div> : <Simulation3D
          focusBridge={focusBridge} onClearBridge={() => setFocusBridgeId(null)}
          result={result}
          state={currentState}
          samples={samples}
          times={times}
          stations={stations}
          stationLoadFailed={stationLoadFailed}
          ports={routePorts}
          elapsedMinutes={playback.elapsedMinutes}
          playing={playback.isPlaying}
          selectedNodeId={selectedNodeId}
          selectedSegmentId={selectedSegmentId}
          onSelectNode={selectNode}
          onSelectSegment={selectSegment}
          onSelectVessel={() => setShowVessel(true)}
        />}
        <aside className="sim-side-rail sim-left-rail" aria-label="Hành trình và phương tiện">
          <JourneySummary result={result} currentDistanceKm={currentState.distanceKm} recommended={recommended}
            comparing={comparison.running} comparisonIssue={comparison.error || result.forecastIssue}
            onCompare={() => {
              if (selectionRef.current?.source === 'recommendation') onBack();
              else if (scenario) onCompare(scenario);
            }} onRetry={comparison.error ? () => setRetryComparison(n => n + 1) : undefined} />
          <VesselInfo vessel={result.vessel} profile={profile} />
        </aside>
        <aside className="sim-side-rail sim-right-rail" aria-label="Thủy văn và an toàn">
          <BridgeChecksPanel result={result} onSeek={seekSection} />
          {showVessel && <VesselInfo vessel={result.vessel} profile={profile} speedKmh={currentState.speedKmh} onClose={() => setShowVessel(false)} />}
          {sectionModel && reading ? <LongitudinalMetrics model={sectionModel} reading={reading} result={result} elapsed={playback.elapsedMinutes}
            firstContact={firstContact} onSeek={seekSection} onCloseVessel={() => setShowVessel(false)} /> : <>
            {!showVessel && (selectedSegment ? <SegmentInfoPanel segment={selectedSegment} nodes={result.route.nodes} playbackWaterM={selectedSegmentWater} />
              : <NodeInfoPanel node={selectedNode} incomingSegment={result.segments.find((segment) => segment.endNodeId === selectedNode?.nodeId)} />)}
            {selectedNode && !showVessel && <p className="sim-node-live">Mực nước nút lúc {formatSimulationTime(currentState.simulationTime)} <strong>{formatMetric(levelAtNode(selectedNode.nodeId), 'm')}</strong></p>}
            <CurrentSimulationStatePanel state={currentState} />
          </>}
          <WarningPanel result={result} onSelectSegment={selectSegmentById} />
        </aside>
        <Timeline
          result={result}
          playback={playback}
          blocked={playbackBlocked}
          currentDistanceKm={currentState.distanceKm}
          onSelectNode={(nodeId) => {
            const node = result.nodes.find((item) => item.nodeId === nodeId);
            if (node) selectNode(node);
          }}
        />
      </main>

      {result.forecastRun.mode !== 'HISTORICAL' && config.pipelineIssue && <details className="sim-data-notice sim-source-details"><summary>Chi tiết nguồn dữ liệu</summary><p>{config.pipelineIssue}</p></details>}
      <div className="sim-data-notice"><Database size={14} /><span>{result.dataNotice} Gợn nước và kích thước cảnh là minh họa.</span></div>

      <div className="sim-chart-grid">
        <SpeedProfileChart result={result} />
        <WaterLevelChart result={result} currentDistanceKm={currentState.distanceKm} samples={samples} simulationTime={currentState.simulationTime}
          model={sectionModel ?? undefined} elapsed={playback.elapsedMinutes} />
        <UKCProfileChart result={result} currentDistanceKm={currentState.distanceKm} />
      </div>
      <ExplanationPanel segment={explanationSegment} />
      <SpeedProfileTable result={result} onSelectSegment={selectSegmentById} />
    </div>
  );
}
