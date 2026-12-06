import { Line } from '@react-three/drei';
import { useMemo } from 'react';
import * as THREE from 'three';
import type { SimulationSegment, WaterSample } from '../../types/simulation';
import type { RiverLayout } from './geometry';
import { CONDITION_META } from './simulationStatus';

interface RoutePathProps {
  layout: RiverLayout;
  samples: WaterSample[];
  segments: SimulationSegment[];
  selectedSegmentId: string | null;
  currentSegmentId: string | null;
  onSelectSegment: (segment: SimulationSegment) => void;
  onHoverSegment: (segment: SimulationSegment | null) => void;
}

export function RoutePath({ layout, samples, segments, selectedSegmentId, currentSegmentId, onSelectSegment, onHoverSegment }: RoutePathProps) {
  const lines = useMemo(() => segments.map((segment, index) => {
    const start = layout.chainages[index];
    const end = layout.chainages[index + 1];
    const points = Array.from({ length: 11 }, (_, sample) => {
      const progress = THREE.MathUtils.lerp(start, end, sample / 10);
      const point = layout.point(progress);
      point.y = layout.waterY(samples, progress) + 0.12;
      return point;
    });
    const heading = layout.frame((start + end) / 2).tangent;
    return { segment, points, arrowHeading: Math.atan2(heading.x, heading.z) };
  }), [layout, samples, segments]);

  return <group>
    {lines.map(({ segment, points, arrowHeading }) => {
      const emphasized = selectedSegmentId === segment.id || currentSegmentId === segment.id;
      const color = CONDITION_META[segment.status].color;
      return <group key={segment.id}>
        {emphasized && <Line points={points} color="#18313d" lineWidth={8} depthWrite={false} renderOrder={2} />}
        <Line points={points} color={color} lineWidth={emphasized ? 5 : 3} renderOrder={3}
          onClick={(event) => { event.stopPropagation(); onSelectSegment(segment); }}
          onPointerOver={(event) => { event.stopPropagation(); onHoverSegment(segment); }}
          onPointerOut={() => onHoverSegment(null)} />
        <group position={points[5]} rotation-y={arrowHeading}>
          <Line points={[[-.30, .04, -.14], [0, .04, .22], [.30, .04, -.14]]} color={color} lineWidth={3} />
        </group>
      </group>;
    })}
  </group>;
}
