export function makeGlb({
  nodes = [] as Record<string, unknown>[],
  min = [-0.085, 0, -0.085],
  max = [0.085, 0.03, 0.085],
  panels = false,
  scale = [1, 1, 1],
  material = 'SFF_PCB_Matte',
} = {}) {
  const positions = new Float32Array([...min, ...max, min[0], max[1], max[2]]);
  const nested = new Set(nodes.flatMap(({ children }) => (children as number[] | undefined) ?? []));
  const doc = {
    asset: { version: '2.0' },
    scene: 0,
    scenes: [{ nodes: [0] }],
    nodes: [{ ...(panels ? {} : { mesh: 0 }), scale, children: nodes.map((_, i) => i + 1).filter(i => !nested.has(i)) }, ...nodes],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 }, material: 0 }] }],
    materials: [{ name: material }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: 'VEC3', min, max }],
    bufferViews: [{ buffer: 0, byteLength: positions.byteLength }],
    buffers: [{ byteLength: positions.byteLength }],
  };
  const json = new TextEncoder().encode(JSON.stringify(doc));
  const length = (json.length + 3) & ~3;
  const buffer = new ArrayBuffer(28 + length + positions.byteLength);
  const view = new DataView(buffer);
  [0x46546c67, 2, buffer.byteLength, length, 0x4e4f534a].forEach((v, i) => view.setUint32(i * 4, v, true));
  new Uint8Array(buffer, 20, length).fill(32).set(json);
  view.setUint32(20 + length, positions.byteLength, true);
  view.setUint32(24 + length, 0x004e4942, true);
  new Float32Array(buffer, 28 + length).set(positions);
  return buffer;
}
