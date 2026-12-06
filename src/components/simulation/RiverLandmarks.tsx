import { Html } from '@react-three/drei';
import { useMemo, type ReactNode } from 'react';
import type { Station } from '../../services/api';
import { type RiverLayout } from './geometry';

export interface WaterwayPort {
  name: string;
  latitude: number;
  longitude: number;
}

export function RiverPorts({ layout, ports }: { layout: RiverLayout; ports: WaterwayPort[] }) {
  const terminals = useMemo(() => {
    const samples = Array.from({ length: 65 }, (_, index) => layout.point(index / 64));
    return ports.flatMap((port) => {
      const position = layout.project(port.latitude, port.longitude);
      const distance = Math.min(...samples.map((point) => point.distanceTo(position)));
      return distance < 6 ? [{ position, port }] : [];
    });
  }, [layout, ports]);
  return <group>
    {terminals.map(({ position, port }) => <group key={port.name} position={position}>
      <mesh position={[0, 1.7, 0]} castShadow receiveShadow><boxGeometry args={[1.2, .25, .98]} /><meshStandardMaterial color="#999387" roughness={0.88} /></mesh>
      {[-.44, .44].map((x) => <mesh key={x} position={[x, .78, .31]}><cylinderGeometry args={[.07, .07, 1.65, 10]} /><meshStandardMaterial color="#666965" /></mesh>)}
      <mesh position={[0, 1.99, -.24]} castShadow><boxGeometry args={[.72, .36, .37]} /><meshStandardMaterial color="#c3bba6" roughness={0.87} /></mesh>
      <mesh position={[0, 2.19, -.24]} castShadow><boxGeometry args={[.8, .07, .43]} /><meshStandardMaterial color="#8c503e" roughness={0.76} /></mesh>
      <Html center position={[0, 2.73, 0]} zIndexRange={[4, 2]} style={{ pointerEvents: 'none' }}><span className="sim-port-tag">{port.name}</span></Html>
    </group>)}
  </group>;
}

export function StationMarkers({ layout, stations, selectedId, popup, onSelect }: {
  layout: RiverLayout; stations: Station[]; selectedId: string | null; popup: ReactNode; onSelect: (station: Station) => void;
}) {
  return <group>
    {stations.map((station) => {
      const position = layout.project(station.latitude, station.longitude);
      position.y = 2.55;
      const selected = station.id === selectedId;
      return <group key={station.id} position={position}>
        <mesh position={[0, -.60, 0]} castShadow>
          <cylinderGeometry args={[.13, .21, 1.18, 14]} /><meshStandardMaterial color="#dce0d8" roughness={0.63} metalness={0.18} />
        </mesh>
        <mesh castShadow onClick={(event) => { event.stopPropagation(); onSelect(station); }}>
          <boxGeometry args={[.38, .26, .32]} /><meshStandardMaterial color={selected ? '#b7ece6' : '#138275'} emissive="#0c887d" emissiveIntensity={selected ? .48 : .12} />
        </mesh>
        <mesh position={[0, .23, 0]}><cylinderGeometry args={[.025, .025, .28, 8]} /><meshStandardMaterial color="#a1b8b0" metalness={0.36} /></mesh>
        <Html center position={[0, .60, 0]} zIndexRange={[9, 6]}>
          <button type="button" className={`sim-station-tag${selected ? ' is-selected' : ''}`} onClick={() => onSelect(station)} aria-label={`Trạm ${station.name}`} aria-pressed={selected}><i />{station.name}</button>
        </Html>
        {selected && <Html position={[0, .96, 0]} zIndexRange={[15, 11]}><div className="sim-station-popup-anchor">{popup}</div></Html>}
      </group>;
    })}
  </group>;
}
