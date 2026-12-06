import type { NavigationBridge } from '../../types/simulation';

/** Local metres: X follows the channel, Z crosses it, Y=0 is the soffit. */
export function BridgeStructure({ bridge, depth }: { bridge: NavigationBridge; depth: number }) {
  const width = bridge.deckLengthM;
  const span = bridge.spanWidthM;
  const road = span * 2.1;
  const pier = Math.max(2, width * .12);
  const beam = Math.max(1.2, span * .021);
  const roadY = beam + .16;
  const tower = span * .24;
  return <group name={bridge.id}>
    <mesh position-y={beam / 2} castShadow receiveShadow>
      <boxGeometry args={[width, beam, road]} /><meshStandardMaterial color="#bac4c5" />
    </mesh>
    <mesh position-y={beam + .08} receiveShadow>
      <boxGeometry args={[width * .97, .16, road]} /><meshStandardMaterial color="#464e53" />
    </mesh>
    {Array.from({ length: 15 }, (_, i) => <mesh key={i} position={[0, roadY + .03, (i - 7) * road / 15]}>
      <boxGeometry args={[.25, .06, road / 32]} /><meshStandardMaterial color="#f4d980" />
    </mesh>)}
    {[-1, 1].map(side => <group key={side}>
      <mesh position={[side * (width / 2 - .25), roadY + .45, 0]}>
        <boxGeometry args={[.5, .9, road]} /><meshStandardMaterial color="#dde4df" />
      </mesh>
      <group position-z={side * (span + pier) / 2}>
        <mesh position-y={-depth / 2} castShadow>
          <boxGeometry args={[width * .86, depth, pier]} /><meshStandardMaterial color="#919b98" />
        </mesh>
        {bridge.id === 'vam-cong' && [-1, 1].map(edge => <group key={edge} position-x={edge * (width / 2 - .6)}>
          <mesh position-y={roadY + tower / 2}>
            <boxGeometry args={[1.2, tower, 1.65]} /><meshStandardMaterial color="#d2dadb" />
          </mesh>
          {[-.39, -.24, .24, .39].map(fraction => {
            const reach = fraction * span;
            return <mesh key={fraction} position={[0, roadY + tower / 2, reach / 2]} rotation-x={-Math.atan2(reach, tower)}>
              <cylinderGeometry args={[.16, .16, Math.hypot(reach, tower), 6]} /><meshStandardMaterial color="#f6eed7" />
            </mesh>;
          })}
        </group>)}
      </group>
    </group>)}
  </group>;
}
