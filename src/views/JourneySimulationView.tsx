import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  BrainCircuit,
  Database,
  PlayCircle,
  RefreshCw,
  Route,
  Ship,
} from 'lucide-react';
import { CurrentSimulationStatePanel } from '../components/simulation/CurrentSimulationState';
import { ExplanationPanel } from '../components/simulation/ExplanationPanel';
import { JourneySummary } from '../components/simulation/JourneySummary';
import { NodeInfoPanel } from '../components/simulation/NodeInfoPanel';
import { SegmentInfoPanel } from '../components/simulation/SegmentInfoPanel';
import { Simulation3D } from '../components/simulation/Simulation3D';
import { SpeedProfileChart } from '../components/simulation/SpeedProfileChart';
import { SpeedProfileTable } from '../components/simulation/SpeedProfileTable';
import { Timeline } from '../components/simulation/Timeline';
import { UKCProfileChart } from '../components/simulation/UKCProfileChart';
import { VesselInfo } from '../components/simulation/VesselInfo';
import { WarningPanel } from '../components/simulation/WarningPanel';
import { WaterLevelChart } from '../components/simulation/WaterLevelChart';
import { useSimulationPlayback } from '../hooks/useSimulationPlayback';
import { simulationApi, toLocalDateTimeInput } from '../services/simulationApi';
import { getCurrentSimulationState } from '../services/simulationEngine';
import type {
  EvaluatedSimulationNode,
  SimulationConfig,
  SimulationResult,
  SimulationSegment,
} from '../types/simulation';
import './JourneySimulationView.css';

export function JourneySimulationView() {
  const [config, setConfig] = useState<SimulationConfig | null>(null);
  const [result, setResult] = useState<SimulationResult | null>(null);
  const [routeId, setRouteId] = useState('');
  const [vesselId, setVesselId] = useState('');
  const [forecastRunId, setForecastRunId] = useState('');
  const [departureTime, setDepartureTime] = useState('');
  const [requiredUKC, setRequiredUKC] = useState(0.30);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [selectedSegmentId, setSelectedSegmentId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const playback = useSimulationPlayback(result?.totalTravelTimeMinutes ?? 0);
  const resetPlayback = playback.reset;

  const applyResult = useCallback((next: SimulationResult) => {
    setResult(next);
    const adjusted = next.segments.find((segment) => segment.speedAdjusted);
    setSelectedSegmentId(adjusted?.id ?? null);
    setSelectedNodeId(adjusted ? null : next.nodes[0]?.nodeId ?? null);
    resetPlayback();
  }, [resetPlayback]);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const nextConfig = await simulationApi.getConfig();
        if (cancelled) return;
        setConfig(nextConfig);
        setRouteId(nextConfig.defaults.routeId);
        setVesselId(nextConfig.defaults.vesselId);
        setForecastRunId(nextConfig.defaults.forecastRunId);
        setRequiredUKC(nextConfig.defaults.configuration.requiredUKC);
        setDepartureTime(toLocalDateTimeInput(nextConfig.defaults.departureTime));
        const initialResult = await simulationApi.run(nextConfig.defaults);
        if (!cancelled) applyResult(initialResult);
      } catch (reason) {
        if (!cancelled) setError(reason instanceof Error ? reason.message : 'Không tải được dữ liệu mô phỏng');
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void load();
    return () => { cancelled = true; };
  }, [applyResult]);

  const runSimulation = async () => {
    if (!config || !routeId || !vesselId || !departureTime || !forecastRunId) return;
    setRunning(true);
    setError('');
    try {
      const next = await simulationApi.run({
        routeId,
        vesselId,
        departureTime: new Date(departureTime).toISOString(),
        forecastRunId,
        configuration: {
          ...config.defaults.configuration,
          requiredUKC,
        },
      });
      applyResult(next);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Không thể chạy kịch bản mô phỏng');
    } finally {
      setRunning(false);
    }
  };

  const selectedNode = useMemo(
    () => result?.nodes.find((node) => node.nodeId === selectedNodeId) ?? null,
    [result, selectedNodeId],
  );
  const selectedSegment = useMemo(
    () => result?.segments.find((segment) => segment.id === selectedSegmentId) ?? null,
    [result, selectedSegmentId],
  );
  const currentState = useMemo(
    () => result ? getCurrentSimulationState(result, playback.elapsedMinutes) : null,
    [result, playback.elapsedMinutes],
  );
  const explanationSegment = selectedSegment?.speedAdjusted
    ? selectedSegment
    : result?.segments.find((segment) => segment.speedAdjusted) ?? null;
  const playbackStatus = playback.progress >= 1
    ? 'COMPLETED'
    : playback.isPlaying ? 'RUNNING' : playback.elapsedMinutes > 0 ? 'PAUSED' : 'READY';

  const selectNode = (node: EvaluatedSimulationNode) => {
    setSelectedNodeId(node.nodeId);
    setSelectedSegmentId(null);
  };
  const selectSegment = (segment: SimulationSegment) => {
    setSelectedSegmentId(segment.id);
    setSelectedNodeId(null);
  };
  const selectSegmentById = (segmentId: string) => {
    const segment = result?.segments.find((item) => item.id === segmentId);
    if (segment) selectSegment(segment);
  };

  if (loading) {
    return (
      <div className="page-container simulation-page">
        <div className="sim-loading-state"><div className="sim-loader" /><strong>Đang khởi tạo simulation engine…</strong><span>Nạp GNN-LSTM mock, bathymetry, route graph và phương tiện.</span></div>
      </div>
    );
  }

  if (!config || !result || !currentState) {
    return (
      <div className="page-container simulation-page">
        <div className="sim-empty-state"><Route size={30} /><h2>Chưa thể khởi tạo mô phỏng</h2><p>{error || 'Backend chưa trả về route, forecast hoặc phương tiện hợp lệ.'}</p><button className="btn-primary" type="button" onClick={() => window.location.reload()}><RefreshCw size={16} /> Thử tải lại</button></div>
      </div>
    );
  }

  return (
    <div className="page-container simulation-page">
      <header className="sim-page-header">
        <div className="sim-title-block">
          <div className="sim-title-icon"><Ship size={22} /></div>
          <div>
            <div className="sim-title-row"><h2>Mô phỏng hành trình</h2><span className="sim-research-badge"><Database size={13} /> RESEARCH PROTOTYPE</span></div>
            <p>GNN-LSTM → Water level → Speed → Squat → UKC → Downstream ETA</p>
          </div>
        </div>
        <div className={`sim-run-status is-${playbackStatus.toLowerCase()}`}><i /> {playbackStatus}</div>
      </header>

      <section className="sim-config-bar" aria-label="Cấu hình mô phỏng">
        <label><span>Tuyến</span><select value={routeId} onChange={(event) => setRouteId(event.target.value)}>{config.routes.map((route) => <option key={route.id} value={route.id}>{route.name}</option>)}</select></label>
        <label><span>Phương tiện</span><select value={vesselId} onChange={(event) => setVesselId(event.target.value)}>{config.vessels.map((vessel) => <option key={vessel.id} value={vessel.id}>{vessel.name}</option>)}</select></label>
        <label><span>Khởi hành</span><input type="datetime-local" value={departureTime} onChange={(event) => setDepartureTime(event.target.value)} /></label>
        <label className="sim-small-input"><span>Required UKC</span><input type="number" min="0.05" max="2" step="0.05" value={requiredUKC} onChange={(event) => setRequiredUKC(Number(event.target.value))} /></label>
        <div className="sim-model-field"><span>Mô hình</span><strong><BrainCircuit size={15} /> GNN-LSTM</strong></div>
        <button type="button" onClick={() => void runSimulation()} disabled={running}><PlayCircle size={17} /> {running ? 'Đang tính lại…' : 'Khởi chạy mô phỏng'}</button>
      </section>

      {error && <div className="sim-error-banner">{error}</div>}
      <div className="sim-data-notice"><Database size={14} /><span>{result.dataNotice}</span><div className="sim-quality-chips"><b>Forecast {result.dataQuality.forecast}</b><b>Bathymetry {result.dataQuality.bathymetry}</b><b>Squat {result.dataQuality.squat}</b><b>UKC {result.dataQuality.ukcRule}</b></div></div>

      <div className="sim-header-facts">
        <span><small>Route</small><strong>{result.route.name}</strong></span>
        <span><small>Vessel</small><strong>{result.vessel.name}</strong></span>
        <span><small>Departure</small><strong>{new Date(result.departureTime).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Ho_Chi_Minh' })}</strong></span>
        <span><small>Forecast run</small><strong>{result.forecastRun.id}</strong></span>
      </div>

      <main className="sim-workspace">
        <Simulation3D
          result={result}
          routeProgress={currentState.routeProgress}
          elapsedMinutes={playback.elapsedMinutes}
          currentSegmentId={currentState.segment?.id ?? null}
          selectedNodeId={selectedNodeId}
          selectedSegmentId={selectedSegmentId}
          onSelectNode={selectNode}
          onSelectSegment={selectSegment}
        />
        <aside className="sim-side-rail">
          <CurrentSimulationStatePanel state={currentState} />
          <JourneySummary result={result} currentDistanceKm={currentState.distanceKm} />
          <WarningPanel result={result} onSelectSegment={selectSegmentById} />
          <VesselInfo vessel={result.vessel} />
          <NodeInfoPanel node={selectedNode} />
          <SegmentInfoPanel segment={selectedSegment} nodes={result.route.nodes} />
        </aside>
      </main>

      <Timeline
        result={result}
        playback={playback}
        currentDistanceKm={currentState.distanceKm}
        onSelectNode={(nodeId) => {
          const node = result.nodes.find((item) => item.nodeId === nodeId);
          if (node) selectNode(node);
        }}
      />

      <div className="sim-chart-grid">
        <SpeedProfileChart result={result} />
        <WaterLevelChart result={result} currentDistanceKm={currentState.distanceKm} />
        <UKCProfileChart result={result} currentDistanceKm={currentState.distanceKm} />
      </div>
      <ExplanationPanel segment={explanationSegment} />
      <SpeedProfileTable result={result} onSelectSegment={selectSegmentById} />
    </div>
  );
}
