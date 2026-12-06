import { useEffect, useLayoutEffect, useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import * as THREE from 'three';
import type { WaterSample } from '../../types/simulation';
import { stripGeometry, surfaceRows, type RiverLayout } from './geometry';

const VERTEX_SHADER = /* glsl */ `
  attribute float hasForecast;
  varying vec3 worldPoint;
  varying vec2 bankUv;
  varying float coverage;
  void main() {
    vec4 world = modelMatrix * vec4(position, 1.0);
    worldPoint = world.xyz;
    bankUv = uv;
    coverage = hasForecast;
    gl_Position = projectionMatrix * viewMatrix * world;
  }
`;

const FRAGMENT_SHADER = /* glsl */ `
  uniform float time;
  uniform float detail;
  varying vec3 worldPoint;
  varying vec2 bankUv;
  varying float coverage;
  void main() {
    vec2 p = worldPoint.xz;
    vec2 waves = vec2(dot(p, vec2(.38, 1.5)), dot(p, vec2(-1.1, .46)));
    vec2 coarse = .065 * cos(waves + vec2(time * 1.1, time * .74));
    vec2 fine = .043 * cos(vec2(p.x * 4.4 + p.y * 4.5, p.x * 3.6 - p.y * 6.8) + time * 1.85) * detail;
    vec3 normal = normalize(vec3(coarse.x + fine.x, 1., coarse.y + fine.y));
    vec3 view = normalize(cameraPosition - worldPoint);
    float fresnel = .025 + .81 * pow(1. - max(dot(normal, view), 0.), 4.);
    vec3 sun = normalize(vec3(-.45, .72, -.42));
    float specular = pow(max(dot(normal, normalize(sun + view)), 0.), 145.);
    float edge = pow(abs(bankUv.x * 2. - 1.), 4.);
    float riffle = .5 + .5 * sin(p.x * .75 + p.y * 2.1 + time * 1.23);
    float bend = 2.0 * sin(dot(p, vec2(.49, .71))) + .7 * sin(dot(p, vec2(-2.7, 1.1)));
    float bands = .55 * sin(p.y * 13. + p.x * 3.8 + time * 1.15 + bend)
      + .24 * sin(p.x * 6.7 - p.y * 3.2 - time * .82 + bend);
    float waveDetail = 1. - smoothstep(.12, .48, length(fwidth(p)));
    vec3 deep = mix(vec3(.145, .178, .155), vec3(.090, .20, .163), coverage);
    vec3 shallows = mix(vec3(.235, .222, .164), vec3(.25, .282, .187), coverage);
    vec3 reflection = mix(vec3(.28, .37, .35), vec3(.54, .69, .74), .66 + .3 * normal.y);
    vec3 water = mix(mix(deep, shallows, edge), reflection, fresnel);
    water += vec3(1., .88, .64) * specular * .76;
    water += vec3(.10, .103, .075) * edge * (.22 + .33 * riffle) * detail;
    water += vec3(.064, .092, .082) * bands * detail * waveDetail;
    float haze = smoothstep(84., 200., distance(cameraPosition, worldPoint));
    gl_FragColor = vec4(mix(water, vec3(.59, .71, .76), haze * .54), .98);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

export function RiverSurface({ layout, samples, reduced }: { layout: RiverLayout; samples: WaterSample[]; reduced: boolean }) {
  const material = useRef<THREE.ShaderMaterial>(null);
  const rows = useMemo(() => surfaceRows(layout, reduced ? 112 : 192), [layout, reduced]);
  const geometry = useMemo(() => {
    const geometry = stripGeometry(layout, rows, 2, (progress, column) => ({
      offset: layout.width(progress) * (column === 0 ? -1 : 1) * 1.13,
      y: 0,
    }));
    const position = geometry.getAttribute('position');
    if (position instanceof THREE.BufferAttribute) position.setUsage(THREE.DynamicDrawUsage);
    geometry.setAttribute('hasForecast', new THREE.Float32BufferAttribute(new Float32Array(rows.length * 2), 1).setUsage(THREE.DynamicDrawUsage));
    return geometry;
  }, [layout, rows]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  const uniforms = useMemo(() => ({ time: { value: 0 }, detail: { value: reduced ? 0.37 : 1 } }), [reduced]);

  useLayoutEffect(() => {
    const position = geometry.getAttribute('position');
    const forecast = geometry.getAttribute('hasForecast');
    rows.forEach((progress, row) => {
      const available = Number(layout.waterLevel(samples, progress) !== null);
      const height = layout.waterY(samples, progress);
      for (let column = 0; column < 2; column += 1) {
        position.setY(row * 2 + column, height);
        forecast.setX(row * 2 + column, available);
      }
    });
    position.needsUpdate = true;
    forecast.needsUpdate = true;
  }, [geometry, layout, rows, samples]);

  useFrame(({ clock }) => {
    if (material.current && !reduced) material.current.uniforms.time.value = clock.elapsedTime;
  });

  return <mesh geometry={geometry} frustumCulled={false}>
    <shaderMaterial ref={material} uniforms={uniforms} vertexShader={VERTEX_SHADER} fragmentShader={FRAGMENT_SHADER} side={THREE.DoubleSide} />
  </mesh>;
}
