import { useEffect, useRef } from 'react';
import { Grid, OrbitControls } from '@react-three/drei';
import { useFrame, useThree } from '@react-three/fiber';
import * as THREE from 'three';
import type {
  EvaluatedSimulationNode,
  SimulationNodeDefinition,
  SimulationSegment,
} from '../../types/simulation';
import { RiverBanks } from './RiverBanks';
import { RiverBed } from './RiverBed';
import { RiverSurface } from './RiverSurface';
import { RouteNode } from './RouteNode';
import { RoutePath } from './RoutePath';
import { Vessel3D } from './Vessel3D';

export type CameraMode = 'overview' | 'top' | 'follow';

interface RiverSceneProps {
  curve: THREE.CatmullRomCurve3;
  routeNodes: SimulationNodeDefinition[];
  evaluatedNodes: EvaluatedSimulationNode[];
  segments: SimulationSegment[];
  routeProgress: number;
  elapsedMinutes: number;
  totalDistanceKm: number;
  currentSegmentId: string | null;
  selectedNodeId: string | null;
  selectedSegmentId: string | null;
  cameraMode: CameraMode;
  onSelectNode: (node: EvaluatedSimulationNode) => void;
  onSelectSegment: (segment: SimulationSegment) => void;
  onHoverSegment: (segment: SimulationSegment | null) => void;
}

export function RiverScene({
  curve,
  routeNodes,
  evaluatedNodes,
  segments,
  routeProgress,
  elapsedMinutes,
  totalDistanceKm,
  currentSegmentId,
  selectedNodeId,
  selectedSegmentId,
  cameraMode,
  onSelectNode,
  onSelectSegment,
  onHoverSegment,
}: RiverSceneProps) {
  const controlsRef = useRef<React.ComponentRef<typeof OrbitControls>>(null);
  const desiredCamera = useRef(new THREE.Vector3(24, 28, 34));
  const desiredTarget = useRef(new THREE.Vector3(0, 0, 0));
  const { camera } = useThree();

  useEffect(() => {
    if (cameraMode === 'top') {
      desiredCamera.current.set(0, 58, 0.01);
      desiredTarget.current.set(0, 0, 0);
    } else if (cameraMode === 'overview') {
      desiredCamera.current.set(24, 28, 34);
      desiredTarget.current.set(0, 0, 0);
    }
  }, [cameraMode]);

  useFrame(() => {
    if (cameraMode === 'follow') {
      const progress = Math.max(0, Math.min(1, routeProgress));
      const point = curve.getPointAt(progress);
      const tangent = curve.getTangentAt(progress).normalize();
      desiredCamera.current.copy(point).add(new THREE.Vector3(-tangent.x * 8, 8, -tangent.z * 8));
      desiredTarget.current.copy(point);
    }
    camera.position.lerp(desiredCamera.current, 0.055);
    if (controlsRef.current) {
      controlsRef.current.target.lerp(desiredTarget.current, 0.09);
      controlsRef.current.update();
    }
  });

  return (
    <>
      <color attach="background" args={['#071521']} />
      <fog attach="fog" args={['#071521', 44, 92]} />
      <ambientLight intensity={0.8} />
      <directionalLight position={[12, 30, 18]} intensity={2.2} castShadow />
      <hemisphereLight args={['#bae6fd', '#17392f', 1.15]} />

      <Grid
        position={[0, -0.55, 0]}
        args={[100, 100]}
        cellSize={2}
        cellThickness={0.5}
        cellColor="#183447"
        sectionSize={10}
        sectionThickness={0.9}
        sectionColor="#20516a"
        fadeDistance={72}
        fadeStrength={1.2}
        infiniteGrid
      />
      <RiverBanks curve={curve} />
      <RiverBed curve={curve} />
      <RiverSurface curve={curve} />
      <RoutePath
        curve={curve}
        nodes={routeNodes}
        evaluatedNodes={evaluatedNodes}
        segments={segments}
        selectedSegmentId={selectedSegmentId}
        currentSegmentId={currentSegmentId}
        elapsedMinutes={elapsedMinutes}
        totalDistanceKm={totalDistanceKm}
        onSelectSegment={onSelectSegment}
        onHoverSegment={onHoverSegment}
      />
      {evaluatedNodes.map((node) => {
        const passed = elapsedMinutes >= node.cumulativeTravelTimeMinutes;
        const current = node.nodeId === (
          evaluatedNodes.find((item) => item.cumulativeTravelTimeMinutes >= elapsedMinutes)?.nodeId
          ?? evaluatedNodes.at(-1)?.nodeId
        );
        return (
          <RouteNode
            key={node.nodeId}
            node={node}
            selected={selectedNodeId === node.nodeId}
            current={current}
            passed={passed}
            onSelect={onSelectNode}
          />
        );
      })}
      <Vessel3D curve={curve} progress={routeProgress} />
      <OrbitControls
        ref={controlsRef}
        makeDefault
        enableDamping
        dampingFactor={0.08}
        minDistance={8}
        maxDistance={75}
        maxPolarAngle={Math.PI / 2.04}
        enablePan={cameraMode !== 'follow'}
        enabled={cameraMode !== 'follow'}
      />
    </>
  );
}
