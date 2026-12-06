import { Html, Line, OrbitControls } from '@react-three/drei';
import { useFrame, useThree } from '@react-three/fiber';
import { useEffect, useMemo, useRef } from 'react';
import * as THREE from 'three';
import type { LongitudinalModel } from '../../services/longitudinalSimulation';
import { formatMetric } from '../../services/simulationApi';
import type { NavigationBridge, SimulationVessel } from '../../types/simulation';
import { CargoVessel } from './Vessel3D';
import { BridgeStructure } from './BridgeStructure';

type Point = [number, number, number];
type SectionReading = ReturnType<LongitudinalModel['at']>;

export type SectionCamera = 'perspective' | 'side' | 'cross';

const WATER_VERTEX = /* glsl */ `
  varying vec3 point;
  void main() {
    vec4 world = modelMatrix * vec4(position, 1.);
    point = world.xyz;
    gl_Position = projectionMatrix * viewMatrix * world;
  }
`;
const WATER_FRAGMENT = /* glsl */ `
  varying vec3 point;
  uniform float time;
  uniform float alpha;
  void main() {
    float ripple = sin(point.x * .7 + point.z * 1.8 + time * 1.5 + sin(point.x * .31));
    float crossWave = cos(point.x * 1.5 - point.z * .9 - time * .9);
    vec3 n = normalize(vec3(.055 * ripple, 1., .069 * crossWave));
    vec3 view = normalize(cameraPosition - point);
    vec3 light = normalize(vec3(-.35, .85, .40));
    float reflection = pow(1. - abs(dot(view, n)), 4.);
    float glint = pow(max(dot(n, normalize(light + view)), 0.), 94.);
    vec3 color = mix(vec3(.037, .21, .25), vec3(.52, .76, .79), .70 * reflection);
    color += vec3(.85, .76, .53) * glint * .90;
    color += vec3(.010, .035, .038) * ripple * crossWave;
    gl_FragColor = vec4(color, alpha);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

function makeStrip(rows: number[], columns: number, vertex: (km: number, column: number) => Point | null, terrain = false) {
  const positions: number[] = [];
  const colors: number[] = [];
  const indices: number[] = [];
  const present: boolean[] = [];
  const gravel = new THREE.Color('#9b8364');
  const sand = new THREE.Color('#b6a080');
  const grass = new THREE.Color('#657751');
  const color = new THREE.Color();
  for (let i = 0; i < rows.length; i += 1) {
    for (let c = 0; c < columns; c += 1) {
      const point = vertex(rows[i], c);
      positions.push(...(point ?? [0, 0, 0]));
      present.push(point !== null);
      const noise = .5 + .5 * Math.sin((point?.[0] ?? 0) * .45 + (point?.[2] ?? 0) * .24 + c * .78);
      color.copy(gravel).lerp(sand, noise * .48);
      if (terrain && point) color.lerp(grass, THREE.MathUtils.smoothstep(Math.abs(point[2]), 22, 36) * (.79 + .18 * noise));
      colors.push(color.r, color.g, color.b);
    }
  }
  const triangle = (a: number, b: number, c: number) => { if (present[a] && present[b] && present[c]) indices.push(a, b, c); };
  for (let i = 0; i < rows.length - 1; i += 1) {
    for (let c = 0; c < columns - 1; c += 1) {
      const a = i * columns + c;
      triangle(a, a + 1, a + columns);
      triangle(a + 1, a + columns + 1, a + columns);
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return geometry;
}

function referenceLines(rows: number[], vertex: (km: number) => Point | null): Point[][] {
  const lines: Point[][] = [];
  let line: Point[] = [];
  for (const km of rows) {
    const point = vertex(km);
    if (point) line.push(point);
    else { if (line.length > 1) lines.push(line); line = []; }
  }
  if (line.length > 1) lines.push(line);
  return lines;
}

function SectionDimension({ x, lo, hi, label, color, z = 1.2, align = 'right' }: {
  x: number; lo: number; hi: number; label: string; color: string; z?: number; align?: 'left' | 'right';
}) {
  return <group>
    <Line points={[[x, lo, z], [x, hi, z]]} color={color} lineWidth={1.6} depthTest={false} />
    <Line points={[[x - 2, lo, z], [x + 2, lo, z]]} color={color} lineWidth={1.6} depthTest={false} />
    <Line points={[[x - 2, hi, z], [x + 2, hi, z]]} color={color} lineWidth={1.6} depthTest={false} />
    <Html position={[x + (align === 'left' ? -2.4 : 2.4), (lo + hi) / 2, z]} zIndexRange={[12, 7]} style={{ pointerEvents: 'none' }}>
      <span className="sim-section-label" style={{ borderColor: color, transform: align === 'left' ? 'translateX(-100%)' : undefined }}>{label}</span>
    </Html>
  </group>;
}

function SectionBridge({ bridge, x, soffit, floor, water, vesselTop, airGap, highlighted }: {
  bridge: NavigationBridge; x: number; soffit: number; floor: number; water: number | null; vesselTop: number | null;
  airGap: number | null; highlighted: boolean;
}) {
  const pierHeight = Math.max(1, soffit - floor);
  const span = bridge.spanWidthM;
  return <group position-x={x}>
    <group position-y={soffit}><BridgeStructure bridge={bridge} depth={pierHeight} /></group>
    <Line points={[[-bridge.deckLengthM / 2, soffit, span / 2 + 4.15], [bridge.deckLengthM / 2, soffit, span / 2 + 4.15]]}
      color={highlighted ? '#ff626a' : '#f8ce79'} lineWidth={2.1} depthTest={false} />
    <Html center position={[0, soffit + 6, 0]} zIndexRange={[8, 3]} style={{ pointerEvents: 'none' }}>
      <span className="sim-section-label">{bridge.name}{bridge.assumed && ' · giả lập'} · đáy cầu {formatMetric(bridge.soffitElevationM, 'm')}</span>
    </Html>
    {water !== null && <SectionDimension x={-bridge.deckLengthM / 2 - 4} lo={vesselTop ?? water} hi={soffit} z={1}
      label={airGap !== null ? `Hở đỉnh tàu ${formatMetric(airGap, 'm')}` : `Tĩnh không ${formatMetric(soffit - water, 'm')}`}
      color={highlighted ? '#ff626a' : '#ffd28c'} />}
  </group>;
}

function ProfileCamera({ mode, revision, extent, bottom, top }: { mode: SectionCamera; revision: number; extent: number; bottom: number; top: number }) {
  const ref = useRef<React.ComponentRef<typeof OrbitControls>>(null);
  const { camera, size, invalidate } = useThree();
  const fit = Math.max(1, 1.4 / Math.max(.6, size.width / Math.max(1, size.height)));
  useEffect(() => {
    const focusY = (bottom + top) / 2;
    const distance = Math.max(extent * .95, (top-bottom)*1.5, 68) * fit;
    if (mode === 'cross') camera.position.set(-distance, focusY + distance * .12, 0);
    else if (mode === 'side') camera.position.set(0, focusY + 3, distance);
    else camera.position.set(-distance * .79, focusY + distance * .37, distance * .71);
    ref.current?.target.set(0, focusY, -3);
    ref.current?.update();
    invalidate();
  }, [mode, revision, camera, extent, fit, invalidate, bottom, top]);
  return <OrbitControls ref={ref} makeDefault enableDamping minDistance={13} maxDistance={extent * 5} maxPolarAngle={Math.PI * .51} />;
}

export function LongitudinalScene({ model, reading, elapsed, extent, vessel, cameraMode, cameraRevision, focusKm, fullSection,
  transparent, onVesselSelect, onContextLost }: {
  model: LongitudinalModel; reading: SectionReading; elapsed: number; extent: number; vessel: SimulationVessel;
  cameraMode: SectionCamera; cameraRevision: number; focusKm?: number; fullSection: boolean; transparent: boolean; onVesselSelect: () => void; onContextLost: () => void;
}) {
  const { gl } = useThree();
  useEffect(() => {
    gl.domElement.addEventListener('webglcontextlost', onContextLost);
    return () => gl.domElement.removeEventListener('webglcontextlost', onContextLost);
  }, [gl, onContextLost]);
  const center = focusKm ?? reading.chainage;
  const datum = model.water(center, elapsed) ?? model.bed(center) ?? 0;
  const left = Math.max(0, center - extent / 1000);
  const right = Math.min(model.routeLength, center + extent / 1000);
  const x = (km: number) => (km - center) * 1000;
  const visibleBridges = model.bridges.filter(b => b.chainageKm + b.deckLengthM / 2000 >= left && b.chainageKm - b.deckLengthM / 2000 <= right);
  const rows = useMemo(() => [...new Set([center, ...model.bedKnots.filter((km) => km > left && km < right),
    ...Array.from({ length: 53 }, (_, index) => left + (right - left) * index / 52)])].sort((a, b) => a - b), [model, center, left, right]);
  const back = Math.max(-155, model.minOffset);
  const surveyedOffsets = model.surveyOffsets.filter((value) => value > back && value < 0);
  const offsetStride = Math.max(1, Math.ceil(surveyedOffsets.length / 158));
  const bankOffsets = fullSection ? [-150, -100, -70, -50, -25, 0, 25, 50, 70, 100, 150] : model.fillBedGaps ? [-70, -50, -25, 0] : model.reconstruction ? [...new Set([-150, -100, -50, 0, 50, 100, 150])]
    : model.surveyed
    ? [back, ...surveyedOffsets.filter((_, index) => index % offsetStride === 0), 0]
    : [back, -32, -29, -27, -24, -17, -11, -6, 0];
  // World dimensions share one scale. The fallback cross-section slopes are purely illustrative.
  const terrain = makeStrip(rows, bankOffsets.length, (km, column) => {
    if (model.sampled && !model.reconstruction && !model.fillBedGaps) return null;
    const offset = bankOffsets[column];
    const bottom = fullSection && model.reconstruction ? model.measuredSurfaceBed(km, offset)
      : model.fillBedGaps || model.reconstruction ? model.surfaceBed(km, offset) : model.bed(km, offset);
    if (bottom === null) return null;
    const rise = model.fillBedGaps || model.surveyed || model.reconstruction ? 0 : 5.7 * THREE.MathUtils.smoothstep(-offset, 18, 30);
    return [x(km), bottom - datum + rise, offset];
  }, !model.reconstruction);
  const face = makeStrip(rows, 2, (km, column) => {
    if (model.sampled && !model.fillBedGaps) return null;
    const bottom = model.bed(km);
    return bottom === null ? null : [x(km), bottom - datum - (column === 0 ? 0 : 10), 0];
  });
  const waterBack = model.surveyed ? back : -27;
  const levels = new Map(rows.map((km) => [km, model.water(km, elapsed)]));
  const level = (km: number) => levels.get(km) ?? null;
  const water = makeStrip(rows, 2, (km, column) => {
    const stage = level(km);
    return stage === null ? null : [x(km), stage - datum, fullSection ? (column === 0 ? 150 : -150) : column === 0 ? 0 : waterBack];
  });
  const waterFace = makeStrip(rows, 2, (km, column) => {
    const stage = level(km);
    const bottom = model.bed(km);
    return stage === null || bottom === null || stage <= bottom ? null : [x(km), (column === 0 ? stage : bottom) - datum, .06];
  });
  useEffect(() => () => { terrain.dispose(); face.dispose(); water.dispose(); waterFace.dispose(); }, [terrain, face, water, waterFace]);
  const waterLines = referenceLines(rows, (km) => { const stage = level(km); return stage === null ? null : [x(km), stage - datum, .12]; });
  const bedLines = referenceLines(rows, (km) => { const bed = model.bed(km); return bed === null ? null : [x(km), bed - datum, .16]; });
  const shoalLines = referenceLines(rows, (km) => { const bed = model.highestBed(km, km); return bed === null ? null : [x(km), bed - datum, .18]; });
  const material = useRef<THREE.ShaderMaterial>(null);
  const uniforms = useMemo(() => ({ time: { value: 0 }, alpha: { value: transparent ? .58 : .96 } }), [transparent]);
  useFrame(({ clock }) => { if (material.current) material.current.uniforms.time.value = clock.elapsedTime; });
  const stage = reading.stage === null ? null : reading.stage - datum;
  const keel = reading.keel === null ? null : reading.keel - datum;
  const roof = reading.roof === null ? null : reading.roof - datum;
  const danger = reading.contact !== null;
  const illustrative = stage === null;
  const vesselStage = stage ?? -datum;
  const dimensionX = (model.length ?? 0) / 2 + 9;
  const tickStepM = extent >= 160 ? 100 : 50;
  const firstTick = Math.ceil(left * 1000 / tickStepM) * tickStepM;
  const tickCount = Math.max(0, Math.floor((right * 1000 - firstTick) / tickStepM) + 1);
  const hazardBridge = reading.contact?.bridge;
  const hazardBottom = hazardBridge ? hazardBridge.soffitElevationM - datum : keel;
  const hazardTop = hazardBridge ? roof : reading.footprintBed === null ? null : reading.footprintBed - datum;

  return <>
    <color attach="background" args={['#c6dce3']} />
    <fog attach="fog" args={['#c6dce3', extent * 1.6, extent * 4]} />
    <hemisphereLight args={['#deeffc', '#6b7361', 1.55]} />
    <directionalLight position={[-53, 86, 47]} intensity={2.35} color="#fff4e2" castShadow
      shadow-mapSize-width={1024} shadow-mapSize-height={1024} shadow-camera-left={-extent} shadow-camera-right={extent}
      shadow-camera-top={extent} shadow-camera-bottom={-extent} shadow-camera-far={extent * 5} shadow-normalBias={.14} />
    <mesh geometry={terrain} receiveShadow><meshStandardMaterial vertexColors roughness={.94} side={THREE.DoubleSide} /></mesh>
    {!fullSection && <mesh geometry={face} receiveShadow><meshStandardMaterial color="#65503e" roughness={.98} side={THREE.DoubleSide} /></mesh>}
    {!fullSection && <mesh geometry={waterFace} renderOrder={4}><meshBasicMaterial color="#3392a4" transparent opacity={.33} depthWrite={false} side={THREE.DoubleSide} /></mesh>}
    <mesh geometry={water} renderOrder={5}><shaderMaterial ref={material} uniforms={uniforms} vertexShader={WATER_VERTEX} fragmentShader={WATER_FRAGMENT}
      transparent depthWrite={false} side={THREE.DoubleSide} /></mesh>
    {bedLines.map((points, index) => <Line key={`bed-${index}`} points={points} color="#f0c590" lineWidth={2.1} />)}
    {shoalLines.map((points,index)=><Line key={`shoal-${index}`} points={points} color="#f4ae42" lineWidth={1.8} dashed dashSize={2} gapSize={1} />)}
    {waterLines.map((points, index) => <Line key={`water-${index}`} points={points} color="#52e8f3" lineWidth={2.5} />)}
    {illustrative && <>
      <gridHelper args={[Math.max(extent * 2, 180), 12, '#649eaa', '#8fb4bd']} position-y={-datum} />
    </>}
    {model.reconstruction?.displayedSourcePoints.filter(([km, offset]) => km >= left && km <= right && Math.abs(offset) <= 150).slice(0, 120).map(([km, offset, elevation, record]) =>
      <mesh key={record} position={[x(km), elevation - datum, offset]}><sphereGeometry args={[.45, 6, 4]} /><meshBasicMaterial color="#25839a" /></mesh>)}
    {Array.from({ length: tickCount }, (_, index) => (firstTick + index * tickStepM) / 1000).map((km) => {
      const bed = model.bed(km);
      return bed === null ? null : <group key={km} position={[x(km), bed - datum, .25]}>
        <Line points={[[0, -.17, 0], [0, -1.15, 0]]} color="#dfcab0" lineWidth={1} />
        <Html center position={[0, -1.75, 0]} zIndexRange={[5, 1]} style={{ pointerEvents: 'none' }}>
          <small className="sim-section-axis">{km.toFixed(3)} km</small>
        </Html>
      </group>;
    })}
    {Math.abs(x(reading.chainage)) <= extent + (model.length ?? 0) / 2 && <group position-x={x(reading.chainage)}>
    {model.length !== null && model.beam !== null && model.draft !== null
      && <group position-y={vesselStage} rotation-y={Math.PI / 2}>
        <CargoVessel length={model.length} width={model.beam} draft={model.draft} type={vessel.type} airDraft={model.height} onSelect={onVesselSelect} />
      </group>}
    {danger && keel !== null && <>
      {hazardBottom !== null && hazardTop !== null && <mesh position={[hazardBridge ? (hazardBridge.chainageKm - reading.chainage) * 1000 : 0,
        (hazardBottom + hazardTop) / 2, .22]} renderOrder={6}>
        <boxGeometry args={[hazardBridge?.deckLengthM ?? model.length ?? 1, Math.max(.22, Math.abs(hazardTop - hazardBottom)), .23]} />
        <meshBasicMaterial color="#ed3745" transparent opacity={.58} depthWrite={false} />
      </mesh>}
      <Line points={[[-dimensionX + 4, keel, .8], [dimensionX - 4, keel, .8]]} color="#fb4c56" lineWidth={3} dashed depthTest={false} />
      <Html center position={[0, Math.max(roof ?? 2, 3) + 5, 1]} zIndexRange={[12, 8]} style={{ pointerEvents: 'none' }}>
        <span className="sim-section-label sim-section-danger">{reading.contact?.kind === 'grounding' ? 'NGUY CƠ MẮC CẠN' : 'NGUY CƠ VA CẦU'}</span>
      </Html>
    </>}
    {stage !== null && keel !== null && <SectionDimension x={dimensionX - 4} lo={keel} hi={stage} label={`Mớn ${formatMetric(model.draft, 'm')}`} color="#76e5ee" align="left" />}
    {keel !== null && reading.footprintBed !== null && reading.ukc !== null && <SectionDimension x={-dimensionX} lo={reading.footprintBed - datum}
      hi={keel} label={`UKC ${formatMetric(reading.ukc, 'm')}`} color={reading.ukcStatus === 'danger' ? '#ff626a' : reading.ukcStatus === 'warning' ? '#ffd28c' : '#b6efca'} />}
    {roof !== null && !danger && <>
      <Line points={[[-dimensionX + 4, roof, .6], [dimensionX - 4, roof, .6]]} color="#f7d992" lineWidth={1.4} dashed />
      <Html center position={[-(model.length ?? 0) * .31, roof + 2.1, .6]} zIndexRange={[7, 3]} style={{ pointerEvents: 'none' }}>
        <span className="sim-section-label">Đỉnh tàu {formatMetric(reading.roof, 'm')}</span>
      </Html>
    </>}
    </group>}
    {visibleBridges
      .map((bridge) => {
        const crossing = reading.crossing.includes(bridge);
        const stageAtBridge = model.water(bridge.chainageKm, elapsed);
        const bridgeBed = model.bed(bridge.chainageKm);
        return <SectionBridge key={bridge.id} bridge={bridge} x={x(bridge.chainageKm)} soffit={bridge.soffitElevationM - datum}
          floor={bridgeBed === null ? -4 : bridgeBed - datum} water={stageAtBridge === null ? null : stageAtBridge - datum}
          vesselTop={crossing ? roof : null} airGap={crossing && roof !== null ? bridge.soffitElevationM - datum - roof : null}
          highlighted={reading.contact?.bridge?.id === bridge.id} />;
      })}
    <ProfileCamera mode={cameraMode} revision={cameraRevision} extent={Math.max(extent, ...visibleBridges.map(b => b.spanWidthM * 1.9))}
      bottom={Math.floor(((model.bed(center) ?? datum - 8)-datum)/5)*5-2}
      top={Math.ceil(Math.max(10, (reading.roof ?? datum) - datum, ...visibleBridges.map(b => b.soffitElevationM - datum + (b.id === 'vam-cong' ? b.spanWidthM * .24 : 0) + 4))/5)*5} />
  </>;
}
