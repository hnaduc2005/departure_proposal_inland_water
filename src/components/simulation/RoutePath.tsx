import { Line } from '@react-three/drei';
import * as THREE from 'three';
import type {
  EvaluatedSimulationNode,
  SimulationNodeDefinition,
  SimulationSegment,
} from '../../types/simulation';
import { CONDITION_META } from './simulationStatus';

interface RoutePathProps {
  curve: THREE.CatmullRomCurve3;
  nodes: SimulationNodeDefinition[];
  evaluatedNodes: EvaluatedSimulationNode[];
  segments: SimulationSegment[];
  selectedSegmentId: string | null;
  currentSegmentId: string | null;
  elapsedMinutes: number;
  totalDistanceKm: number;
  onSelectSegment: (segment: SimulationSegment) => void;
  onHoverSegment: (segment: SimulationSegment | null) => void;
}

export function RoutePath({
  curve,
  nodes,
  evaluatedNodes,
  segments,
  selectedSegmentId,
  currentSegmentId,
  elapsedMinutes,
  totalDistanceKm,
  onSelectSegment,
  onHoverSegment,
}: RoutePathProps) {
  const nodeById = new Map(nodes.map((node) => [node.id, node]));
  const evaluatedById = new Map(evaluatedNodes.map((node) => [node.nodeId, node]));

  return (
    <group>
      {segments.map((segment) => {
        const start = nodeById.get(segment.startNodeId);
        const end = nodeById.get(segment.endNodeId);
        if (!start || !end) return null;
        const selected = selectedSegmentId === segment.id;
        const current = currentSegmentId === segment.id;
        const completed = elapsedMinutes >= (
          evaluatedById.get(segment.endNodeId)?.cumulativeTravelTimeMinutes ?? Number.POSITIVE_INFINITY
        );
        const startProgress = start.distanceFromStartKm / totalDistanceKm;
        const endProgress = end.distanceFromStartKm / totalDistanceKm;
        const points = Array.from({ length: 13 }, (_, index) => {
          const progress = startProgress + (endProgress - startProgress) * (index / 12);
          return curve.getPointAt(Math.max(0, Math.min(1, progress))).add(new THREE.Vector3(0, 0.18, 0));
        });
        const color = selected
          ? '#f8fafc'
          : current
            ? '#22d3ee'
            : completed
              ? '#64748b'
              : CONDITION_META[segment.status].color;
        return (
          <Line
            key={segment.id}
            points={points}
            color={color}
            lineWidth={selected ? 8 : current ? 7 : 4.5}
            transparent
            opacity={completed && !selected ? 0.56 : 0.92}
            onClick={(event) => {
              event.stopPropagation();
              onSelectSegment(segment);
            }}
            onPointerOver={(event) => {
              event.stopPropagation();
              document.body.style.cursor = 'pointer';
              onHoverSegment(segment);
            }}
            onPointerOut={() => {
              document.body.style.cursor = 'default';
              onHoverSegment(null);
            }}
          />
        );
      })}
    </group>
  );
}
