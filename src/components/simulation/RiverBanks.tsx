import { useEffect, useLayoutEffect, useMemo, useRef } from 'react';
import * as THREE from 'three';
import { ELEVATION_SCALE, riverBankHeight, stripGeometry, surfaceRows, type RiverLayout } from './geometry';

const LATERAL_OFFSETS = [0, 0.15, 0.44, 0.85, 1.45, 2.8, 4.6, 6.8, 9.6, 13, 17, 23, 31, 43, 57];
const EARTH = new THREE.Color('#665443');
const SEDIMENT = new THREE.Color('#a79768');
const MEADOW = new THREE.Color('#677b42');
const GREEN = new THREE.Color('#354f31');
const TREE_COLORS = ['#294733', '#406140', '#546e3e', '#324e36'];

const noise = (value: number) => {
  const wave = Math.sin(value * 91.783 + 12.74) * 43758.5453;
  return wave - Math.floor(wave);
};

const GROUND_GLSL = /* glsl */ `
  varying vec3 groundWorld;
  float soilHash(vec2 point) { return fract(sin(dot(point, vec2(127.1, 311.7))) * 43758.5453123); }
  float soilNoise(vec2 point) {
    vec2 corner = floor(point);
    vec2 fraction = fract(point);
    vec2 blend = fraction * fraction * (3. - 2. * fraction);
    return mix(mix(soilHash(corner), soilHash(corner + vec2(1., 0.)), blend.x),
      mix(soilHash(corner + vec2(0., 1.)), soilHash(corner + vec2(1., 1.)), blend.x), blend.y);
  }
`;

const textureGround: THREE.MeshStandardMaterial['onBeforeCompile'] = (shader) => {
  shader.vertexShader = shader.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 groundWorld;')
    .replace('#include <begin_vertex>', '#include <begin_vertex>\ngroundWorld = (modelMatrix * vec4(transformed, 1.)).xyz;');
  shader.fragmentShader = shader.fragmentShader.replace('#include <common>', `#include <common>\n${GROUND_GLSL}`)
    .replace('#include <color_fragment>', /* glsl */ `
      #include <color_fragment>
      vec2 ground = groundWorld.xz;
      float vegetation = soilNoise(ground * 1.35) * .66 + soilNoise(ground * 5.8) * .34;
      float grain = soilNoise(ground * 14.0);
      vec2 fields = vec2(ground.x + ground.y * .13, ground.y - ground.x * .18);
      float row = .5 + .5 * sin(fields.y * 9.5 + soilNoise(fields * .9) * 2.1);
      float furrows = smoothstep(.49, .9, row) * smoothstep(.32, .62, soilNoise(fields * .23));
      diffuseColor.rgb *= .78 + vegetation * .36 + grain * .14 - furrows * .075;
    `);
};

function treeCanopy(reduced: boolean) {
  const geometry = new THREE.IcosahedronGeometry(1, reduced ? 2 : 3);
  const vertices = geometry.getAttribute('position');
  const greens: number[] = [];
  for (let i = 0; i < vertices.count; i += 1) {
    const x = vertices.getX(i), y = vertices.getY(i), z = vertices.getZ(i);
    const speck = Math.sin(x * 9 + z * 6) * Math.cos(y * 12 - x * 7);
    const radial = 1 + speck * .095 + Math.sin(z * 16) * .038;
    vertices.setXYZ(i, x * radial, y * radial, z * radial);
    const shade = .88 + speck * .082 + Math.max(0, y) * .055;
    greens.push(shade, shade, shade);
  }
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(greens, 3));
  return geometry;
}

function groundHeight(progress: number, side: number, lateral: number) {
  return riverBankHeight(progress, side) + (Math.sin(progress * 24 + side) * 0.32 + Math.sin(lateral * 0.68) * 0.12)
    * THREE.MathUtils.smoothstep(lateral, 1.4, 4) + THREE.MathUtils.smoothstep(lateral, 7, 55) * 0.28;
}

function makeTerrain(layout: RiverLayout, side: number) {
  return stripGeometry(layout, surfaceRows(layout, 208), LATERAL_OFFSETS.length, (progress, column) => {
    const lateral = LATERAL_OFFSETS[column];
    const variation = Math.cos(progress * 123 + lateral * 0.85) * Math.sin(progress * 39 - side);
    const foot = (layout.bed(progress) ?? -5) * ELEVATION_SCALE + 0.86;
    const slope = THREE.MathUtils.smoothstep(lateral, 0, 1.45);
    const fieldBand = noise(Math.floor(progress * 31) + side * 67 + Math.floor(lateral / 4.5) * 108);
    const subtleRows = Math.sin(lateral * 3.9 - progress * 110) * (lateral > 5 ? 0.035 : 0);
    const land = MEADOW.clone().lerp(GREEN, fieldBand * 0.48 + subtleRows).multiplyScalar(0.96 + variation * 0.08);
    const color = EARTH.clone().lerp(SEDIMENT, THREE.MathUtils.smoothstep(lateral, 0, 0.55));
    color.lerp(land, THREE.MathUtils.smoothstep(lateral, 0.42, 1.3));
    return { offset: side * (layout.width(progress) * 0.975 + lateral),
      y: THREE.MathUtils.lerp(foot, groundHeight(progress, side, lateral), slope), color };
  });
}

export function RiverBanks({ layout, reduced }: { layout: RiverLayout; reduced: boolean }) {
  const banks = useMemo(() => [-1, 1].map((side) => makeTerrain(layout, side)), [layout]);
  const canopy = useMemo(() => treeCanopy(reduced), [reduced]);
  useEffect(() => () => { banks.forEach((geometry) => geometry.dispose()); }, [banks]);
  useEffect(() => () => canopy.dispose(), [canopy]);
  const trunks = useRef<THREE.InstancedMesh>(null);
  const foliage = useRef<THREE.InstancedMesh>(null);
  const trees = useMemo(() => {
    const count = reduced ? 124 : 270;
    return Array.from({ length: count }, (_, index) => {
      const side = index % 2 === 0 ? 1 : -1;
      const progress = noise(index + 1) * 1.21 - 0.105;
      const lateral = 1.48 + noise(index + 812) ** 2.4 * 12;
      const { point, side: across } = layout.frame(progress);
      point.addScaledVector(across, side * (layout.width(progress) + lateral));
      point.y = groundHeight(progress, side, lateral) - 0.05;
      return { point, size: 0.52 + noise(index + 103) * 0.82, angle: noise(index + 19) * Math.PI * 2 };
    });
  }, [layout, reduced]);

  useLayoutEffect(() => {
    if (!trunks.current || !foliage.current) return;
    const transform = new THREE.Object3D();
    const color = new THREE.Color();
    trees.forEach(({ point, size, angle }, index) => {
      transform.rotation.set(0.06, angle, 0.07);
      transform.position.copy(point).y += size * 0.62;
      transform.scale.set(size * 0.11, size * 1.25, size * 0.11);
      transform.updateMatrix();
      trunks.current!.setMatrixAt(index, transform.matrix);
      for (let lobe = 0; lobe < 3; lobe += 1) {
        const turn = angle + lobe * 2.1;
        transform.position.set(point.x + Math.cos(turn) * size * 0.25,
          point.y + (0.94 + lobe * 0.19) * size, point.z + Math.sin(turn) * size * 0.25);
        transform.scale.set(size * (0.5 - lobe * 0.055), size * 0.54, size * (0.53 - lobe * 0.065));
        transform.updateMatrix();
        foliage.current!.setMatrixAt(index * 3 + lobe, transform.matrix);
        foliage.current!.setColorAt(index * 3 + lobe, color.set(TREE_COLORS[(index + lobe) % TREE_COLORS.length]));
      }
    });
    trunks.current.instanceMatrix.needsUpdate = true;
    foliage.current.instanceMatrix.needsUpdate = true;
    if (foliage.current.instanceColor) foliage.current.instanceColor.needsUpdate = true;
    trunks.current.computeBoundingSphere();
    foliage.current.computeBoundingSphere();
  }, [trees]);

  return <>
    {banks.map((geometry, index) => <mesh key={index} geometry={geometry} receiveShadow>
      <meshStandardMaterial vertexColors roughness={0.96} side={THREE.DoubleSide} onBeforeCompile={textureGround} />
    </mesh>)}
    <instancedMesh ref={trunks} args={[undefined, undefined, trees.length]} castShadow={!reduced}>
      <cylinderGeometry args={[0.25, 0.65, 1, 6]} /><meshStandardMaterial color="#564331" roughness={0.96} />
    </instancedMesh>
    <instancedMesh ref={foliage} args={[canopy, undefined, trees.length * 3]} castShadow={!reduced} receiveShadow>
      <meshStandardMaterial roughness={0.91} vertexColors />
    </instancedMesh>
  </>;
}
