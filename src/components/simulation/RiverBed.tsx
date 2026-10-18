import { useMemo } from 'react';
import * as THREE from 'three';
import { createRibbonGeometry } from './geometry';

interface RiverBedProps {
  curve: THREE.CatmullRomCurve3;
}

export function RiverBed({ curve }: RiverBedProps) {
  const geometry = useMemo(
    () => createRibbonGeometry(curve, (progress) => 3.0 + Math.sin(progress * Math.PI * 5) * 0.32, -0.48),
    [curve],
  );
  return (
    <mesh geometry={geometry} receiveShadow>
      <meshStandardMaterial color="#263d3a" roughness={1} side={THREE.DoubleSide} />
    </mesh>
  );
}
