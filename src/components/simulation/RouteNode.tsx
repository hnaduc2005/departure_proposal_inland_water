import { Html } from '@react-three/drei';
import { useFrame } from '@react-three/fiber';
import { useRef } from 'react';
import type { ThreeEvent } from '@react-three/fiber';
import * as THREE from 'three';
import type { EvaluatedSimulationNode } from '../../types/simulation';
import { CONDITION_META } from './simulationStatus';

interface RouteNodeProps {
  node: EvaluatedSimulationNode;
  position: THREE.Vector3;
  endpoint: boolean;
  selected: boolean;
  current: boolean;
  passed: boolean;
  onSelect: (node: EvaluatedSimulationNode) => void;
}

export function RouteNode({ node, position, endpoint, selected, current, passed, onSelect }: RouteNodeProps) {
  const markerRef = useRef<THREE.Mesh>(null);
  const meta = CONDITION_META[node.status];
  const baseScale = selected ? 1.38 : node.status === 'RESTRICTED' ? 1.16 : 1;

  useFrame(({ clock }) => {
    if (!markerRef.current) return;
    const pulse = current ? 1 + Math.sin(clock.elapsedTime * 4) * 0.12 : 1;
    markerRef.current.scale.setScalar(baseScale * pulse);
  });

  return (
    <group position={position}>
      <mesh
        ref={markerRef}
        castShadow
        onClick={(event: ThreeEvent<MouseEvent>) => {
          event.stopPropagation();
          onSelect(node);
        }}
      >
        <sphereGeometry args={[endpoint ? 0.24 : 0.13, 18, 18]} />
        <meshStandardMaterial
          color={meta.color}
          emissive={meta.color}
          emissiveIntensity={current ? 0.9 : selected ? 0.7 : passed ? 0.34 : 0.16}
          roughness={0.36}
        />
      </mesh>
      <mesh position={[0, -0.12, 0]}>
        <cylinderGeometry args={[0.032, 0.05, 0.29, 12]} />
        <meshStandardMaterial color="#dbeafe" />
      </mesh>
      {(endpoint || selected) && <Html center zIndexRange={[4, 1]} position={[0, 0.56, 0]}>
        <button
          type="button"
          className={`sim-node-label ${selected ? 'is-selected' : ''} ${current ? 'is-current' : ''}`}
          onClick={(event) => {
            event.stopPropagation();
            onSelect(node);
          }}
          title={`${node.name} · ${node.waterLevelM?.toFixed(2) ?? '—'} m · ${meta.label}`}
          aria-label={`Mở thông tin ${node.name}`}
        >
          {endpoint ? node.sequence === 1 ? 'Điểm đầu' : 'Điểm cuối' : String(node.sequence).padStart(2, '0')}
        </button>
      </Html>}
    </group>
  );
}
