import { useEffect, useRef, type ReactNode } from 'react';
import { Html, OrbitControls } from '@react-three/drei';
import { useFrame, useThree } from '@react-three/fiber';
import * as THREE from 'three';
import type { Station } from '../../services/api';
import type { EvaluatedSimulationNode, NavigationBridge, SimulationResult, SimulationSegment, WaterSample } from '../../types/simulation';
import { RiverBanks } from './RiverBanks';
import { RiverBed } from './RiverBed';
import { RiverPorts, StationMarkers, type WaterwayPort } from './RiverLandmarks';
import { RiverSurface } from './RiverSurface';
import { RouteNode } from './RouteNode';
import { RoutePath } from './RoutePath';
import { Vessel3D } from './Vessel3D';
import { ELEVATION_SCALE, riverBankHeight, type RiverLayout } from './geometry';
import { BridgeStructure } from './BridgeStructure';

export type CameraMode = 'overview' | 'top' | 'follow' | 'station';
export interface CameraRequest { mode: CameraMode }

// The overview uses a schematic ship and river width. Anchor the bridge at
// its fixed reference elevation and draw its opening at the vessel scale.
function overviewSoffit(bridge: NavigationBridge) {
  const reference = bridge.referenceWaterLevelM ?? 0;
  return reference * ELEVATION_SCALE + (bridge.soffitElevationM - reference) * .055;
}

interface RiverSceneProps {
  layout: RiverLayout;
  focusBridge?: NavigationBridge;
  result: SimulationResult;
  samples: WaterSample[];
  stations: Station[];
  ports: WaterwayPort[];
  selectedStation: Station | null;
  stationPopup: ReactNode;
  routeProgress: number;
  elapsedMinutes: number;
  playing: boolean;
  currentSegmentId: string | null;
  selectedNodeId: string | null;
  selectedSegmentId: string | null;
  cameraRequest: CameraRequest;
  reduced: boolean;
  onSelectNode: (node: EvaluatedSimulationNode) => void;
  onSelectSegment: (segment: SimulationSegment) => void;
  onHoverSegment: (segment: SimulationSegment | null) => void;
  onSelectStation: (station: Station) => void;
  onSelectVessel: () => void;
  onContextLost: () => void;
}

function RiverCamera({ layout, request, station, progress, waterY, focusBridge, totalKm }: {
  layout: RiverLayout; request: CameraRequest; station: Station | null; progress: number; waterY: number;
  focusBridge?: NavigationBridge; totalKm: number;
}) {
  const controls = useRef<React.ComponentRef<typeof OrbitControls>>(null);
  const flight = useRef<{ position: THREE.Vector3; target: THREE.Vector3 } | null>(null);
  const previousShip = useRef<THREE.Vector3 | null>(null);
  const { camera, gl, size, invalidate } = useThree();
  const ship = layout.point(progress).setY(waterY + 0.5);
  const target = useRef(ship);
  useEffect(() => { target.current = ship; }, [ship]);

  const activeStation = request.mode === 'station' ? station : null;
  const aspect = size.width / Math.max(1, size.height);
  useEffect(() => {
    const state = controls.current;
    if (!state) return;
    previousShip.current = null;
    const fit = Math.max(1, 1.53 / Math.max(aspect, 0.55));
    const focus = new THREE.Vector3();
    const position = new THREE.Vector3(3, 65 * fit, 95 * fit);
    if (request.mode === 'top') position.set(0, 116 * fit, 0.05);
    if (request.mode === 'follow') {
      focus.copy(target.current);
      position.copy(focus).add(new THREE.Vector3(-6, 4.4, 6.5));
      previousShip.current = focus.clone();
    }
    if (activeStation) {
      focus.copy(layout.project(activeStation.latitude, activeStation.longitude)).setY(3.05);
      position.copy(focus).add(new THREE.Vector3(5, 8, 14));
    }
    if (focusBridge) {
      previousShip.current = null;
      const fraction = focusBridge.chainageKm / totalKm;
      const { point, tangent, side } = layout.frame(fraction);
      const height = overviewSoffit(focusBridge);
      const distance = Math.max(8, height * 1.6, layout.width(fraction) * 4) * fit;
      focus.copy(point).setY(height * .62);
      position.copy(focus).addScaledVector(tangent, -distance).addScaledVector(side, distance * .58);
      position.y += distance * .42;
    }
    flight.current = { position, target: focus };
    invalidate();
  }, [request, activeStation, focusBridge, totalKm, layout, aspect, invalidate]);

  useFrame((_state, delta) => {
    const state = controls.current;
    if (!state) return;
    const pending = flight.current;
    const tracked = previousShip.current;
    if (request.mode === 'follow' && tracked) {
      const movement = target.current.clone().sub(tracked);
      if (pending) {
        pending.position.add(movement);
        pending.target.add(movement);
      } else if (movement.lengthSq() > 0) {
        camera.position.add(movement);
        state.target.add(movement);
        state.update();
      }
      tracked.copy(target.current);
    }
    if (pending) {
      const easing = 1 - Math.exp(-Math.min(delta, 0.05) * 8);
      camera.position.lerp(pending.position, easing);
      state.target.lerp(pending.target, easing);
      state.update();
      if (camera.position.distanceToSquared(pending.position) + state.target.distanceToSquared(pending.target) < 0.002) flight.current = null;
      else invalidate();
    }
  });

  return <OrbitControls ref={controls} makeDefault enableDamping dampingFactor={0.09} minDistance={2.8}
    maxDistance={290} maxPolarAngle={Math.PI / 2.06} enablePan={request.mode !== 'follow'} domElement={gl.domElement}
    onStart={() => { flight.current = null; }} />;
}

export function RiverScene({ layout, result, samples, stations, ports, selectedStation, stationPopup, focusBridge,
  routeProgress, elapsedMinutes, playing, currentSegmentId, selectedNodeId, selectedSegmentId,
  cameraRequest, reduced, onSelectNode, onSelectSegment, onHoverSegment, onSelectStation,
  onSelectVessel, onContextLost }: RiverSceneProps) {
  const { gl } = useThree();
  useEffect(() => {
    const element = gl.domElement;
    element.addEventListener('webglcontextlost', onContextLost);
    return () => element.removeEventListener('webglcontextlost', onContextLost);
  }, [gl, onContextLost]);
  const currentNodeId = result.nodes.find((node) => node.cumulativeTravelTimeMinutes >= elapsedMinutes)?.nodeId;

  return <>
    <color attach="background" args={['#bbd3dc']} />
    <fog attach="fog" args={['#bbd3dc', 83, 204]} />
    <hemisphereLight args={['#e4f1ff', '#858467', 1.65]} />
    <directionalLight position={[-57, 88, -51]} intensity={2.35} color="#fff1d8" castShadow={!reduced}
      shadow-mapSize-width={2048} shadow-mapSize-height={2048} shadow-camera-left={-84} shadow-camera-right={84}
      shadow-camera-top={70} shadow-camera-bottom={-70} shadow-camera-near={0.1} shadow-camera-far={210}
      shadow-bias={-0.0002} shadow-normalBias={0.14} />
    <mesh rotation-x={-Math.PI / 2} position={[0, -3.2, 0]} receiveShadow>
      <planeGeometry args={[620, 620]} /><meshStandardMaterial color="#777f59" roughness={1} />
    </mesh>
    {result.route.bathymetrySource !== 'SURVEY_POINTS' && <RiverBed layout={layout} />}
    <RiverBanks layout={layout} reduced={reduced} />
    <RiverSurface layout={layout} samples={samples} reduced={reduced} />
    {result.longitudinalProfile?.bridges.filter(bridge => bridge.datum === result.longitudinalProfile?.waterDatum).map(bridge => {
      const fraction = bridge.chainageKm / result.route.totalLengthKm;
      const { point, tangent } = layout.frame(fraction);
      const across = layout.width(fraction) * 1.7 / bridge.spanWidthM;
      const soffit = overviewSoffit(bridge);
      const scaleY = Math.max(.055, across);
      const deckWidth = bridge.deckLengthM * Math.max(.055, across);
      const deckEnd = bridge.spanWidthM * 1.05 * across;
      const deckTop = (Math.max(1.2, bridge.spanWidthM * .021) + .16) * scaleY;
      return <group key={bridge.id} position={point.setY(soffit)} rotation-y={-Math.atan2(tangent.z, tangent.x)}>
        <group scale={[Math.max(.055, across), scaleY, across]}>
          <BridgeStructure bridge={bridge} depth={(soffit + 3.2) / scaleY} />
        </group>
        {[-1, 1].map(side => {
          const drop = soffit + deckTop - riverBankHeight(fraction, -side);
          const run = Math.max(3, Math.abs(drop) * 4);
          return <mesh key={side} position={[0, deckTop - drop / 2 - .05, side * (deckEnd + run / 2)]}
            rotation-x={side * Math.atan2(drop, run)} receiveShadow>
            <boxGeometry args={[deckWidth, .1, Math.hypot(drop, run)]} /><meshStandardMaterial color="#555d61" />
          </mesh>;
        })}
        <Html center position={[0, 1.25, 0]} zIndexRange={[9, 3]} style={{pointerEvents: 'none'}}>
          <span className="sim-section-label">{bridge.name} · km {bridge.chainageKm.toFixed(3)}</span>
        </Html>
      </group>;
    })}
    <RiverPorts layout={layout} ports={ports} />
    <RoutePath layout={layout} samples={samples} segments={result.segments} selectedSegmentId={selectedSegmentId}
      currentSegmentId={currentSegmentId} onSelectSegment={onSelectSegment} onHoverSegment={onHoverSegment} />
    {result.nodes.map((node, index) => {
      const distance = layout.chainages[index];
      const { point, side } = layout.frame(distance);
      const endpoint = index === 0 || index === result.nodes.length - 1;
      const position = point.addScaledVector(side, endpoint ? -0.84 : -0.52).setY(layout.waterY(samples, distance) + 0.19);
      return <RouteNode key={node.nodeId} node={node} position={position} endpoint={endpoint}
        selected={selectedNodeId === node.nodeId} current={currentNodeId === node.nodeId}
        passed={elapsedMinutes >= node.cumulativeTravelTimeMinutes} onSelect={onSelectNode} />;
    })}
    <Vessel3D layout={layout} samples={samples} progress={routeProgress} vessel={result.vessel} moving={playing}
      reduced={reduced} onSelect={onSelectVessel} />
    <StationMarkers layout={layout} stations={stations} selectedId={selectedStation?.id ?? null} popup={stationPopup} onSelect={onSelectStation} />
    <RiverCamera layout={layout} request={cameraRequest} station={selectedStation} progress={routeProgress} waterY={layout.waterY(samples, routeProgress)} focusBridge={focusBridge} totalKm={result.route.totalLengthKm} />
  </>;
}
