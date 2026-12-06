import { useEffect, useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import type { SimulationVessel, WaterSample } from '../../types/simulation';
import type { RiverLayout } from './geometry';

const HULL_SECTIONS = [[-.50, .31], [-.44, .48], [-.27, .50], [.18, .50], [.34, .45], [.45, .27], [.50, .042]];

function hullSurface(bottom: number, top: number, flare: number) {
  const vertices: number[] = [];
  const faces: number[] = [];
  HULL_SECTIONS.forEach(([longitudinal, beam], index) => {
    vertices.push(-beam * flare, bottom, longitudinal, beam * flare, bottom, longitudinal,
      beam, top, longitudinal, -beam, top, longitudinal);
    if (index === 0) { faces.push(0, 2, 1, 0, 3, 2); return; }
    for (let edge = 0; edge < 4; edge += 1) {
      const a = (index - 1) * 4 + edge;
      const b = (index - 1) * 4 + (edge + 1) % 4;
      faces.push(a, b, a + 4, b, b + 4, a + 4);
    }
    if (index === HULL_SECTIONS.length - 1) {
      const end = index * 4;
      faces.push(end, end + 1, end + 2, end, end + 2, end + 3);
    }
  });
  const mesh = new THREE.BufferGeometry();
  mesh.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3));
  mesh.setIndex(faces);
  mesh.computeVertexNormals();
  return mesh;
}

interface Vessel3DProps {
  layout: RiverLayout;
  samples: WaterSample[];
  progress: number;
  vessel: SimulationVessel;
  moving: boolean;
  reduced: boolean;
  onSelect: () => void;
}

export function CargoVessel({ length, width, draft, type, meterScale = 1, airDraft = null, onSelect }: {
  length: number; width: number; draft: number; type: string; meterScale?: number; airDraft?: number | null; onSelect?: () => void;
}) {
  const draftRatio = draft / width;
  const upperHull = useMemo(() => hullSurface(0, 0.19, 0.91), []);
  const lowerHull = useMemo(() => hullSurface(-draftRatio, 0, 0.72), [draftRatio]);
  useEffect(() => () => upperHull.dispose(), [upperHull]);
  useEffect(() => () => lowerHull.dispose(), [lowerHull]);
  const container = /container|công.ten.nơ/i.test(type);
  const hullColor = container ? '#204158' : /sà lan|barge/i.test(type) ? '#173c44' : '#413530';

  return <group onClick={onSelect ? (event) => { event.stopPropagation(); onSelect(); } : undefined}>
    <mesh geometry={lowerHull} scale={[width * meterScale, width * meterScale, length * meterScale]} castShadow>
      <meshStandardMaterial color="#923f27" side={THREE.DoubleSide} roughness={0.76} />
    </mesh>
    <group scale={[width * meterScale, (airDraft === null ? width : airDraft / .881) * meterScale, length * meterScale]}>
      <mesh geometry={upperHull} castShadow receiveShadow><meshStandardMaterial color={hullColor} side={THREE.DoubleSide} roughness={0.63} metalness={0.22} /></mesh>
      <mesh position={[0, .195, -.015]} receiveShadow><boxGeometry args={[.93, .025, .84]} /><meshStandardMaterial color="#82796a" roughness={0.9} /></mesh>
      <mesh position={[0, .36, -.355]} castShadow><boxGeometry args={[.69, .32, .17]} /><meshStandardMaterial color="#d9d8cb" roughness={0.61} /></mesh>
      <mesh position={[0, .525, -.35]} castShadow><boxGeometry args={[.77, .065, .19]} /><meshStandardMaterial color="#f1ead4" roughness={0.64} /></mesh>
      {[-.23, 0, .23].map((x) => <mesh key={x} position={[x, .435, -.267]}>
        <boxGeometry args={[.194, .10, .008]} /><meshStandardMaterial color="#234151" metalness={0.62} roughness={0.23} />
      </mesh>)}
      {[-1, 1].map((side) => <group key={side}>
        <mesh position={[side * .35, .435, -.355]}><boxGeometry args={[.012, .10, .106]} /><meshStandardMaterial color="#284d5a" metalness={0.55} roughness={0.22} /></mesh>
        <mesh position={[side * .46, .267, .02]}><boxGeometry args={[.024, .026, .72]} /><meshStandardMaterial color="#c0ad7e" metalness={0.22} roughness={0.7} /></mesh>
        {[-.26, -.10, .06, .22, .34].map((z) => <mesh key={z} position={[side * .456, .23, z]}>
          <boxGeometry args={[.021, .085, .009]} /><meshStandardMaterial color="#b0a185" roughness={0.8} />
        </mesh>)}
        <mesh position={[side * .23, .21, .43]} rotation-z={Math.PI / 2}><cylinderGeometry args={[.043, .043, .12, 12]} /><meshStandardMaterial color="#3c4947" /></mesh>
      </group>)}
      <mesh position={[.24, .65, -.385]} castShadow><cylinderGeometry args={[.029, .038, .21, 10]} /><meshStandardMaterial color="#525a4a" metalness={0.27} /></mesh>
      <mesh position={[-.035, .716, -.31]}><cylinderGeometry args={[.011, .016, .33, 8]} /><meshStandardMaterial color="#dce1d7" /></mesh>
      <mesh position={[-.035, .819, -.31]}><boxGeometry args={[.26, .026, .015]} /><meshStandardMaterial color="#c7d0c6" /></mesh>
      {[0, 1, 2, 3].map((row) => <mesh key={row} position={[0, container ? .29 : .235, -.157 + row * .135]} castShadow>
        <boxGeometry args={[.76, container ? .17 : .06, .128]} />
        <meshStandardMaterial color={container ? ['#945331', '#9b7748', '#3d6a68', '#914837'][row] : row % 2 ? '#606656' : '#737965'} roughness={0.86} metalness={0.16} />
      </mesh>)}
    </group>
  </group>;
}

export function Vessel3D({ layout, samples, progress, vessel, moving, reduced, onSelect }: Vessel3DProps) {
  const group = useRef<THREE.Group>(null);
  const width = vessel.widthM && vessel.widthM > 0 ? vessel.widthM : 10;
  const length = vessel.lengthM && vessel.lengthM > 0 ? vessel.lengthM : 60;
  const position = layout.point(progress);
  const tangent = layout.frame(progress).tangent;
  const heading = Math.atan2(tangent.x, tangent.z);
  position.y = layout.waterY(samples, progress);
  useFrame(({ clock }) => {
    if (group.current) group.current.rotation.z = reduced || !moving ? 0 : Math.sin(clock.elapsedTime * 1.35) * 0.027;
  });
  return <group position={position} rotation-y={heading}>
    <group ref={group}><CargoVessel width={width} length={length} draft={vessel.draftM} airDraft={vessel.airDraftM} type={vessel.type} meterScale={0.055} onSelect={onSelect} /></group>
  </group>;
}
