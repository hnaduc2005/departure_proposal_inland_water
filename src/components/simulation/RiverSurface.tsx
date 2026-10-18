import { useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import { createRibbonGeometry } from './geometry';

interface RiverSurfaceProps {
  curve: THREE.CatmullRomCurve3;
}

export function RiverSurface({ curve }: RiverSurfaceProps) {
  const waterMaterial = useRef<THREE.MeshStandardMaterial>(null);
  const riverGeometry = useMemo(
    () => createRibbonGeometry(curve, (progress) => 3.15 + Math.sin(progress * Math.PI * 5) * 0.38, 0),
    [curve],
  );

  useFrame(({ clock }) => {
    if (!waterMaterial.current) return;
    const pulse = (Math.sin(clock.elapsedTime * 0.7) + 1) / 2;
    waterMaterial.current.emissiveIntensity = 0.12 + pulse * 0.08;
    waterMaterial.current.roughness = 0.26 + pulse * 0.05;
  });

  return (
    <mesh geometry={riverGeometry} receiveShadow>
        <meshStandardMaterial
          ref={waterMaterial}
          color="#147ea0"
          emissive="#0d607b"
          metalness={0.08}
          roughness={0.28}
          transparent
          opacity={0.92}
          side={THREE.DoubleSide}
        />
    </mesh>
  );
}
