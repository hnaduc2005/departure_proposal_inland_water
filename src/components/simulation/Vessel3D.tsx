import { useEffect, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';

interface Vessel3DProps {
  curve: THREE.CatmullRomCurve3;
  progress: number;
}

export function Vessel3D({ curve, progress }: Vessel3DProps) {
  const groupRef = useRef<THREE.Group>(null);
  const targetProgressRef = useRef(progress);
  const renderedProgressRef = useRef(progress);

  useEffect(() => {
    targetProgressRef.current = Math.max(0, Math.min(1, progress));
  }, [progress]);

  useFrame(() => {
    const group = groupRef.current;
    if (!group) return;
    renderedProgressRef.current = THREE.MathUtils.lerp(
      renderedProgressRef.current,
      targetProgressRef.current,
      0.16,
    );
    const point = curve.getPointAt(renderedProgressRef.current);
    const tangent = curve.getTangentAt(renderedProgressRef.current).normalize();
    group.position.copy(point).add(new THREE.Vector3(0, 0.56, 0));
    group.rotation.y = Math.atan2(tangent.x, tangent.z);
  });

  return (
    <group ref={groupRef} scale={0.72}>
      <mesh castShadow position={[0, 0.08, 0]}>
        <boxGeometry args={[1.25, 0.28, 2.8]} />
        <meshStandardMaterial color="#f97316" roughness={0.45} metalness={0.15} />
      </mesh>
      <mesh castShadow position={[0, 0.38, 0.46]}>
        <boxGeometry args={[0.82, 0.56, 0.88]} />
        <meshStandardMaterial color="#f8fafc" roughness={0.35} />
      </mesh>
      <mesh position={[0, 0.45, -0.13]}>
        <boxGeometry args={[0.78, 0.15, 0.34]} />
        <meshStandardMaterial color="#0f172a" emissive="#0ea5e9" emissiveIntensity={0.18} />
      </mesh>
      <mesh position={[0, 0.08, -1.6]} rotation={[Math.PI / 2, 0, 0]}>
        <coneGeometry args={[0.62, 0.9, 4]} />
        <meshStandardMaterial color="#f97316" />
      </mesh>
      <mesh position={[0, 0.92, 0.45]}>
        <cylinderGeometry args={[0.025, 0.025, 0.9, 8]} />
        <meshStandardMaterial color="#e2e8f0" />
      </mesh>
      <pointLight position={[0, 0.7, 1.1]} color="#f8fafc" intensity={0.8} distance={5} />
    </group>
  );
}
