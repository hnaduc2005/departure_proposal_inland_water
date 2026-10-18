import { Suspense, useMemo, useState } from 'react';
import { Canvas } from '@react-three/fiber';
import { Crosshair, Eye, LocateFixed, Map as MapIcon } from 'lucide-react';
import type {
  EvaluatedSimulationNode,
  SimulationResult,
  SimulationSegment,
} from '../../types/simulation';
import { createRouteCurve } from './geometry';
import { RiverScene, type CameraMode } from './RiverScene';
import { CONDITION_META } from './simulationStatus';

interface Simulation3DProps {
  result: SimulationResult;
  routeProgress: number;
  elapsedMinutes: number;
  currentSegmentId: string | null;
  selectedNodeId: string | null;
  selectedSegmentId: string | null;
  onSelectNode: (node: EvaluatedSimulationNode) => void;
  onSelectSegment: (segment: SimulationSegment) => void;
}

export function Simulation3D({
  result,
  routeProgress,
  elapsedMinutes,
  currentSegmentId,
  selectedNodeId,
  selectedSegmentId,
  onSelectNode,
  onSelectSegment,
}: Simulation3DProps) {
  const [cameraMode, setCameraMode] = useState<CameraMode>('overview');
  const [hoveredSegment, setHoveredSegment] = useState<SimulationSegment | null>(null);
  const curve = useMemo(() => createRouteCurve(result.route.nodes), [result.route.nodes]);
  const byId = useMemo(
    () => new Map(result.route.nodes.map((node) => [node.id, node.name])),
    [result.route.nodes],
  );

  return (
    <section className="sim-scene-shell" aria-label="Mô hình 3D tuyến sông">
      <div className="sim-scene-toolbar">
        <span className="sim-live-chip"><span /> 3D WATERWAY DIGITAL TWIN</span>
        <div className="sim-camera-controls">
          <button type="button" className={cameraMode === 'overview' ? 'is-active' : ''} onClick={() => setCameraMode('overview')}><MapIcon size={14} /> Overview</button>
          <button type="button" className={cameraMode === 'top' ? 'is-active' : ''} onClick={() => setCameraMode('top')}><Crosshair size={14} /> Top view</button>
          <button type="button" className={cameraMode === 'follow' ? 'is-active' : ''} onClick={() => setCameraMode('follow')}><LocateFixed size={14} /> Follow vessel</button>
        </div>
      </div>
      <div className="sim-scene-canvas">
        <Canvas camera={{ position: [24, 28, 34], fov: 44 }} dpr={[1, 1.5]} shadows>
          <Suspense fallback={null}>
            <RiverScene
              curve={curve}
              routeNodes={result.route.nodes}
              evaluatedNodes={result.nodes}
              segments={result.segments}
              routeProgress={routeProgress}
              elapsedMinutes={elapsedMinutes}
              totalDistanceKm={result.totalDistanceKm}
              currentSegmentId={currentSegmentId}
              selectedNodeId={selectedNodeId}
              selectedSegmentId={selectedSegmentId}
              cameraMode={cameraMode}
              onSelectNode={onSelectNode}
              onSelectSegment={onSelectSegment}
              onHoverSegment={setHoveredSegment}
            />
          </Suspense>
        </Canvas>
      </div>
      <div className="sim-scene-legend">
        <span><i className="safe" /> Phù hợp</span>
        <span><i className="warning" /> Cảnh báo</span>
        <span><i className="restricted" /> Hạn chế</span>
        <span><i className="unknown" /> Chưa đủ dữ liệu</span>
      </div>
      {hoveredSegment && (
        <div className="sim-segment-tooltip">
          <Eye size={15} />
          <div>
            <strong>{hoveredSegment.name} · {CONDITION_META[hoveredSegment.status].label}</strong>
            <small>{byId.get(hoveredSegment.startNodeId)} → {byId.get(hoveredSegment.endNodeId)} · {hoveredSegment.lengthKm.toFixed(1)} km</small>
            <small>{hoveredSegment.recommendedSpeedKmh} km/h · WL {hoveredSegment.waterLevelM?.toFixed(2) ?? '—'} m · UKC {hoveredSegment.ukcM?.toFixed(2) ?? '—'} m</small>
          </div>
        </div>
      )}
    </section>
  );
}
