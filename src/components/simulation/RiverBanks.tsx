import { useMemo } from 'react';
import * as THREE from 'three';
import { createRibbonGeometry } from './geometry';

interface RiverBanksProps {
  curve: THREE.CatmullRomCurve3;
}

export function RiverBanks({ curve }: RiverBanksProps) {
  const geometry = useMemo(
    () => createRibbonGeometry(curve, (progress) => 5.6 + Math.sin(progress * Math.PI * 5) * 0.45, -0.15),
    [curve],
  );
  return (
    <mesh geometry={geometry} receiveShadow>
      <meshStandardMaterial color="#315446" roughness={0.98} />
    </mesh>
  );
}
