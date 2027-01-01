// stdin: resolved load_manifest() data. Export the same closed-case assembly as Studio.
import { readFileSync, writeFileSync } from 'node:fs';
import { basename, extname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js';

const build = JSON.parse(readFileSync(0, 'utf8'));
if (build.base.length !== 1) throw Error('Automatic wiring requires one chassis GLB');
if (build.cableStudy !== undefined && typeof build.cableStudy !== 'boolean') throw Error('Expected a boolean cableStudy');
if (build.cableLengthsMm !== undefined) {
  const lengths = build.cableLengthsMm;
  if (!lengths || typeof lengths !== 'object' || Array.isArray(lengths) ||
    Object.entries(lengths).some(([key, mm]) =>
      !['atx24', 'eps8', 'pcie8', '12v2x6'].includes(key) || !Number.isFinite(mm) || mm <= 0)) {
    throw Error('Expected positive cableLengthsMm values for atx24, eps8, pcie8 or 12v2x6');
  }
}
const server = await createServer({
  root: fileURLToPath(new URL('../../', import.meta.url)), configFile: false,
  server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true },
});
const engine = path => server.ssrLoadModule('/src/engine/' + path + '.ts');
try {
  const { routeInternalCables, mergeByMaterial, powerLengthReport } = await engine('assembly/cableAssembly');
  const { buildAioCoolantTubes, resolveAioTubeLengthMm } = await engine('assembly/aioBuilder');
  const { categoryOfSocket } = await engine('assembly/matingSystem');
  const { HARDWARE_CATALOG } = await engine('domain/hardwareCatalog');
  const { CABLE_STYLES } = await engine('assembly/cableStyles');
  const cableStyle = build.cableStyle ?? 'carbon-black';
  if (!Object.hasOwn(CABLE_STYLES, cableStyle)) throw Error('Unknown cable style');

  // Geometry only. No network or image decoding is needed for routing.
  globalThis.self = globalThis;
  globalThis.createImageBitmap = async () => ({ width: 1, height: 1 });
  globalThis.ProgressEvent ??= class {};
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
  loader.manager = new THREE.LoadingManager().setURLModifier(url => {
    if (!/^(blob:|data:)/.test(url)) throw Error('Use self-contained GLBs');
    return url;
  });
  const models = [];
  async function load(file) {
    const data = readFileSync(file);
    const gltf = await loader.parseAsync(data.buffer.slice(data.byteOffset, data.byteOffset + data.length), '');
    const sockets = new Map();
    gltf.scene.traverse(node => {
      const name = node.userData.name ?? node.name;
      if (name.startsWith('socket_') && !sockets.has(name)) sockets.set(name, node);
    });
    models.push({ owner: basename(file, extname(file)), sockets });
    return gltf.scene;
  }

  const caseRoot = await load(build.base[0]);
  const caseParts = [...caseRoot.children];
  const caseBox = new THREE.Box3().setFromObject(caseRoot, true).expandByScalar(-.006);
  const mountedHardware = new Map(), hardware = new Map();
  const selection = { mobo:null, gpu:null, psu:null, ram:null, cooler:null, fan_top:null, fan_rear:null };
  for (const {glb, socket, from} of build.mounts) {
    const target = models.find(m => (!from || m.owner === from) && m.sockets.has(socket))?.sockets.get(socket);
    if (!target) throw Error('Unknown socket ' + socket);
    // Flatten the frame so a motherboard's obstacle boxes never include its DIMMs or cooler.
    target.updateWorldMatrix(true, false);
    const frame = new THREE.Group();
    target.matrixWorld.decompose(frame.position, frame.quaternion, frame.scale);
    caseRoot.add(frame);
    const group = await load(glb);
    frame.add(group);
    const category = categoryOfSocket(socket);
    const item = HARDWARE_CATALOG.find(p => p.glbUrl && basename(p.glbUrl) === basename(glb));
    if (category && item) selection[category] = item.id;
    hardware.set(category && !hardware.has(category) ? category : socket, group);
    mountedHardware.set(socket, { group });
  }
  caseRoot.updateMatrixWorld(true);
  const context = {
    caseRoot, caseBox, mountedHardware: hardware,
    cableStudy: build.cableStudy, cableLengthsMm: build.cableLengthsMm,
  };
  const cooler = HARDWARE_CATALOG.find(p => p.id === selection.cooler);
  const hoses = buildAioCoolantTubes(context, cableStyle, undefined, /white/i.test(cooler?.name ?? ''),
    resolveAioTubeLengthMm(cooler) * .001);
  context.previous = hoses.children.flatMap(node => node.userData.route ? [node.userData.route] : []);
  const {built, materials, swaps, omitted, powerReport} = routeInternalCables({
    selection, cableStyle, density: build.cableDensity ?? 'full', caseParts, mountedHardware,
    context,
  });
  const leads = Object.fromEntries(built.children.map(lead =>
    [lead.name, Math.round(lead.userData.route.curve.getLength() * 1000)]));
  for (const [index, hose] of context.previous.entries()) {
    leads['aio_hose_' + (index + 1)] = Math.round(hose.curve.getLength() * 1000);
  }
  if (hoses.children.length) built.add(hoses);
  const cableLengths = powerLengthReport(built);
  const storage = Object.fromEntries(built.children.filter(lead => lead.userData.storage).map(lead => [lead.name, lead.userData.storage]));
  const tied = built.children.filter(lead => lead.userData.tied).map(lead => lead.name);
  const folded = built.children.filter(lead => lead.userData.folded).map(lead => lead.name);
  const output = new THREE.Group();
  for (const [name, mat] of Object.entries(materials)) mat.name ||= 'SFF_' + name;
  // Keep braid relief on textile sleeves only, including accent strands.
  const finish = CABLE_STYLES[cableStyle].finish;
  materials.sleeve.name = finish === 'sleeved' ? 'SFF_Sleeve' : finish === 'silicon' ? 'SFF_Silicone' : 'SFF_Silver';
  if (materials.accent !== materials.sleeve) materials.accent.name = 'SFF_Sleeve_Accent';
  // Inspection export keeps the PSU and selected leads in their routed positions.
  // Solve against the entire build before isolating them.
  const power = process.argv.includes('--inspect-power');
  const inspect = power || process.argv.includes('--inspect-atx');
  if (inspect) {
    const selected = built.children.filter(lead => power
      ? /^cable_(atx|eps|gpu)_/.test(lead.name) : lead.name === 'cable_atx_24pin');
    if (!selected.length || !hardware.has('psu')) throw Error('No power lead to inspect');
    built.clear().add(...selected);
  }
  mergeByMaterial(built, output);
  if (inspect) {
    hardware.get('psu').traverse(node => {
      if (!node.isMesh) return;
      const materials = [node.material].flat().map(m => new THREE.MeshStandardMaterial({
        color: m.color, roughness: m.roughness, metalness: m.metalness, name: m.name,
      }));
      const mesh = new THREE.Mesh(node.geometry, materials.length === 1 ? materials[0] : materials);
      mesh.applyMatrix4(node.matrixWorld);
      mesh.name = node.name;
      output.add(mesh);
    });
  }
  const replace = [];
  for (const [node, rest] of inspect ? [] : swaps) {
    replace.push(node.userData.name ?? node.name);
    if (rest) {
      const part = new THREE.Mesh(rest, materials.plastic);
      part.applyMatrix4(node.matrixWorld);
      output.add(part);
    }
  }
  // GLTFExporter uses the browser's FileReader for the binary chunk.
  globalThis.FileReader = class {
    async readAsArrayBuffer(blob) {
      this.result = await blob.arrayBuffer();
      this.onloadend();
    }
  };
  if (output.children.length) {
    const data = await new GLTFExporter().parseAsync(output, { binary: true });
    writeFileSync(process.argv[2], new Uint8Array(data));
  }
  console.log(JSON.stringify({leads, omitted, replace, tied, folded, storage, cableLengths, powerReport}));
} finally {
  await server.close();
}
