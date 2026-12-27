import { afterAll, beforeAll, expect, it, vi } from 'vitest';
import * as THREE from 'three';
import { loadModel, mountBuild, worldBoxMm } from './datum-scene';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { evaluateCompatibility, getCatalogItem } from '../../src/engine/domain/hardwareCatalog';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import { extractSocketFrames, matchSockets } from '../../src/engine/assembly/matingSystem';
import { boardAnchorId, initSocketAnchors, setBoardFrames, type SocketAnchorHost } from '../../src/engine/assembly/socketManager';
import { applyRailOffset, chooseMount, seatPart } from '../../src/engine/assembly/variableMounting';
import { buildAioCoolantTubes } from '../../src/engine/assembly/aioBuilder';
import { analyzeAirflow } from '../../src/engine/simulation/airflowAnalyzer';
import { parseInitialStateFromUrl, sanitizeRestoredStudioConfig } from '../../src/utils/studioConfig';

import { installDevParts, restoreCatalog } from './fixtures_dev_parts';

beforeAll(installDevParts);
afterAll(restoreCatalog);

const defaults = DEFAULT_STUDIO_CONFIG.mountOptions;
const m2 = getCaseDefinition('ncase-m2-round');
const loadFrames = async () => extractSocketFrames(await loadModel(m2.glbUrl));

it('round trips URL and saved settings and safely clamps untrusted offsets', () => {
  expect(defaults).toEqual({ psuPosition: 'front', psuFlip: false, gpuMountMode: 'horizontal',
    fanTopDirection: 'exhaust', fanRearDirection: 'exhaust', fanRailOffsetMm: 0,
    aioHoseOrientationDeg: 0, coolerOrientationDeg: 0 });
  const mountOptions = { psuPosition: 'side', psuFlip: true, gpuMountMode: 'vertical',
    fanTopDirection: 'intake', fanRearDirection: 'intake', fanRailOffsetMm: -18,
    aioHoseOrientationDeg: 270, coolerOrientationDeg: 90 };
  const params = new URLSearchParams({ case: 'dan-a4-h2o', mountOptions: JSON.stringify(mountOptions) });
  const { config } = parseInitialStateFromUrl(params.toString(), () => false);
  expect(config.caseId).toBe('dan-a4-h2o');
  expect(config.mountOptions).toEqual(mountOptions);
  expect(sanitizeRestoredStudioConfig(JSON.parse(JSON.stringify(config)), config.caseId).mountOptions).toEqual(mountOptions);
  expect(sanitizeRestoredStudioConfig({ mountOptions: { fanRailOffsetMm: 99, coolerOrientationDeg: 45 } },
    m2.id).mountOptions).toEqual({ ...defaults, fanRailOffsetMm: 30 });
});

it('selects mutually exclusive front and side sockets and flips around local Z', async () => {
  const frames = await loadFrames();
  const item = getCatalogItem('sf1000')!;
  const front = matchSockets(frames, 'socket_psu_', item.mountInterface!)[0];
  const side = chooseMount(frames, item, item.mountInterface!, { ...defaults, psuPosition: 'side' })!;
  expect(front.name).toBe('socket_psu_sfx');
  expect(side.socketId).toBe('socket_psu_sfx_side');
  expect(front.position.x * frames.get(side.socketId)!.position.x).toBeLessThan(0);
  const part = await loadModel(item.glbUrl!);
  const anchor = new THREE.Group();
  seatPart(anchor, part, item, { ...defaults, psuFlip: true }, false);
  expect(new THREE.Vector3(0, 1, 0).applyQuaternion(part.quaternion).y).toBeCloseTo(-1);
  seatPart(anchor, part, item, defaults, false);
  expect(part.quaternion.w).toBe(1);
  frames.delete(front.name);
  expect(chooseMount(frames, item, item.mountInterface!, defaults)?.adapter?.childSocket).toBe('socket_psu_sfx');
});

it.each([
  ['sf1000', 'socket_psu_atx', 'socket_psu_sfx'],
  ['loki-1000-sfxl', 'socket_psu_atx', 'socket_psu_sfx'],
  ['rtx-5090-fe', 'socket_gpu_vertical', 'socket_gpu_pcie'],
])('mounts %s through its actual plate and child frame', async (id, socket, child) => {
  const frames = await loadFrames();
  const item = getCatalogItem(id)!;
  expect(chooseMount(frames, item, item.mountInterface!, defaults)).toBeUndefined();
  const options = { ...defaults, psuPosition: 'atx-adapter', gpuMountMode: 'vertical' } as const;
  const choice = chooseMount(frames, item, item.mountInterface!, options)!;
  expect(choice.socketId).toBe(socket);
  const plate = await loadModel(choice.adapter!.glbUrl);
  const part = await loadModel(item.glbUrl!);
  const anchor = new THREE.Group();
  anchor.position.copy(frames.get(socket)!.position);
  anchor.quaternion.copy(frames.get(socket)!.quaternion);
  seatPart(anchor, part, item, options, false, choice.adapter, plate);
  expect(plate.parent).toBe(anchor);
  expect(part.parent).toBe(plate.getObjectByName(child));
  expect(part.position.length()).toBe(0);
  if (item.category === 'gpu') {
    const size = worldBoxMm(part).getSize(new THREE.Vector3());
    expect(size.y).toBeGreaterThan(size.x);
  }
});

it.each(['top', 'rear'])('reverses %s fan flow, keeps screw faces and clamps the rail', async side => {
  const frame = (await loadFrames()).get('socket_fan_' + side + '_1')!;
  const position = frame.position.clone();
  applyRailOffset(position, frame, 100);
  expect(position.sub(frame.position).length()).toBeCloseTo(.03);
  expect(side === 'top' ? position.z : position.y).toBeCloseTo(.03);
  const item = getCatalogItem(side === 'top' ? 'phanteks-t30' : 'nf-a9x14-black')!;
  const part = item.glbUrl ? await loadModel(item.glbUrl) : new THREE.Group();
  const options = { ...defaults, fanTopDirection: 'intake', fanRearDirection: 'intake' } as const;
  seatPart(new THREE.Group(), part, item, options, false);
  expect(part.position.y).toBeCloseTo(item.specs.heightMm! / 1000);
  expect(new THREE.Vector3(0, 1, 0).applyQuaternion(part.quaternion).y).toBeCloseTo(-1);
  const analysis = analyzeAirflow({ ...m2.defaultSelection, fan_rear: 'nf-a9x14-black' },
    { top: options.fanTopDirection, rear: options.fanRearDirection, fanRpm: 1200,
      showArrows: false, showParticles: true }, m2.id);
  expect(analysis.intakeCfm).toBeGreaterThan(0);
  expect(analysis.exhaustCfm).toBe(0);
});

it('assembles DAN with native GPU and routes both hoses at every block angle', async () => {
  const dan = getCaseDefinition('dan-a4-h2o');
  const build = await mountBuild(dan.id, dan.defaultSelection);
  expect(build.unmounted).toEqual([]);
  expect(build.mounted.has('socket_gpu_pcie')).toBe(true);
  const block = build.mounted.get('socket_cooler_cpu')! as THREE.Group;
  const item = getCatalogItem(dan.defaultSelection.cooler)!;
  const positions = new Set<string>();
  for (const aioHoseOrientationDeg of [0, 90, 180, 270] as const) {
    seatPart(build.anchors.get('socket_cooler_cpu')!, block, item, { ...defaults, aioHoseOrientationDeg }, true);
    build.caseRoot.updateMatrixWorld(true);
    const port = block.getObjectByName('port_tube_1')!.getWorldPosition(new THREE.Vector3());
    positions.add(port.toArray().map(v => v.toFixed(4)).join());
    const tubes = buildAioCoolantTubes({ ...build, mountedHardware: build.mounted });
    const routes = tubes.children.filter(node => node.userData.route);
    expect(routes).toHaveLength(2);
    expect(routes.some(n => [0, 1].some(t => n.userData.route.curve.getPointAt(t).distanceTo(port) < .0005))).toBe(true);
  }
  expect(positions.size).toBe(4);
}, 30000);

it('rotates an air cooler around Y without moving its contact plane', async () => {
  const item = getCatalogItem('pa120-mini')!;
  const part = await loadModel(item.glbUrl!);
  for (const coolerOrientationDeg of [90, 0] as const) {
    seatPart(new THREE.Group(), part, item, { ...defaults, coolerOrientationDeg }, false);
    expect(part.position.length()).toBe(0);
    expect(part.quaternion.angleTo(new THREE.Quaternion())).toBeCloseTo(coolerOrientationDeg * Math.PI / 180);
  }
});

it.each(['lp-p8', 'ncase-m2-round', 'formd-t1', 'dan-a4-h2o'] as const)('checks board and PSU interfaces for %s', async id => {
  const def = getCaseDefinition(id);
  const frames = extractSocketFrames(await loadModel(def.glbUrl));
  for (const name of ['matx-b850m', 'atx-x870e', 'tfx-500w']) {
    const item = getCatalogItem(name)!;
    const fits = id === m2.id && name === 'matx-b850m';
    const notices = evaluateCompatibility({ ...def.defaultSelection, [item.category]: name }, id);
    expect(notices.some(n => n.level === 'warn' && n.message.includes(item.formFactor!))).toBe(!fits);
    expect(matchSockets(frames, 'socket_' + item.category + '_', item.mountInterface!)).toHaveLength(fits ? 1 : 0);
  }
});

it('remounts cached hardware, detaches plates and invalidates cable routes on option changes', async () => {
  const { createHeadlessStudioEngine } = await import('./studioEngineFixture');
  const pool = new Map<string, THREE.Group>();
  const psu = getCatalogItem('sf1000')!.glbUrl!;
  const gpu = getCatalogItem('rtx-5090-fe')!.glbUrl!;
  const plate = '/models/ATX-to-SFX-Bracket.glb';
  const riser = '/models/Vertical-GPU-Riser.glb';
  for (const url of [psu, gpu, plate, riser]) pool.set(url, await loadModel(url));
  const rebuildPowerCables = vi.fn();
  const socketRoot = new THREE.Group();
  // Exercise the actual selection lifecycle without constructing a WebGL renderer.
  const { engine } = createHeadlessStudioEngine({
    caseDef: m2, caseSocketFrames: await loadFrames(), socketRoot,
    currentExplode: 0, glbHardwarePool: pool, glbFailedIds: new Set(),
    config: { ...DEFAULT_STUDIO_CONFIG, caseId: m2.id },
    invalidate: vi.fn(), applyRgbToggle: vi.fn(), recomputeHardwareMetrics: vi.fn(),
    rebuildPowerCables, rebuildAirflow: vi.fn(),
  });
  engine.setBuildSelection({ ...m2.defaultSelection, mobo: null, ram: null, cooler: null, fan_top: null });
  expect(pool.get(psu)!.parent?.name).toBe('socket_psu_sfx');
  engine.updateConfig({ mountOptions: { ...defaults, psuPosition: 'side' } });
  expect(pool.get(psu)!.parent?.name).toBe('socket_psu_sfx_side');
  engine.updateConfig({ mountOptions: { ...defaults, psuPosition: 'atx-adapter', gpuMountMode: 'vertical' } });
  expect(pool.get(psu)!.parent).toBe(pool.get(plate)!.getObjectByName('socket_psu_sfx'));
  expect(pool.get(gpu)!.parent).toBe(pool.get(riser)!.getObjectByName('socket_gpu_pcie'));
  engine.updateConfig({ mountOptions: defaults });
  expect(pool.get(plate)!.parent).toBeNull();
  expect(pool.get(riser)!.parent).toBeNull();
  expect(pool.get(gpu)!.parent).toBe(socketRoot.getObjectByName('socket_gpu_pcie'));
  expect(rebuildPowerCables).toHaveBeenCalledTimes(4);
});

it.each([
  ['fractal-design-terra', 'nh-l12s', 'emtek-rtx-3050-storm-x-nano'],
  ['fractal-design-ridge', 'is-55-black', 'gainward-rtx-5070-ti-phoenix-s'],
  ['fractal-design-mood', 'axp120-x67', 'sapphire-rx-9060-xt-pulse-oc'],
  ['jonsplus-z20', 'nh-u12a-chromax-black', 'sapphire-rx-9070-xt-pulse'],
  ['deepcool-ch170', 'krakencore240', 'msi-rtx-5060-ventus-2x-oc'],
] as const)('mounts real GLBs and restores the %s deep link', async (id, cooler, gpu) => {
  const { config } = parseInitialStateFromUrl('case=' + id, () => false);
  expect(config.caseId).toBe(id);
  const selection = { ...getCaseDefinition(id).defaultSelection, cooler, gpu };
  expect(evaluateCompatibility(selection, id).filter(n => n.level === 'warn')).toEqual([]);
  const scene = await mountBuild(id, selection);
  expect(scene.unmounted).toEqual([]);
  for (const category of ['gpu', 'cooler', 'psu', 'mobo', 'ram']) {
    expect(worldBoxMm(scene.byCategory.get(category)!).isEmpty()).toBe(false);
  }
  expect(scene.mounted.has('socket_rad_top')).toBe(cooler === 'krakencore240');
});

it.each(['fractal-design-meshify-2', 'fractal-design-define-7', 'fractal-design-north', 'fractal-design-north-xl'] as const)(
  'fits the default ATX assembly above the PSU chamber in %s', async id => {
    const def = getCaseDefinition(id);
    expect(parseInitialStateFromUrl('case=' + id, () => false).config.caseId).toBe(id);
    expect(evaluateCompatibility(def.defaultSelection, id).filter(n => n.level === 'warn')).toEqual([]);
    const build = await mountBuild(id, def.defaultSelection);
    expect(build.unmounted).toEqual([]);
    const chamber = worldBoxMm(build.caseRoot.getObjectByName('S01_PSU')!);
    const [w, d, h] = def.summary.dimensionsMm!;
    const envelope = new THREE.Box3(new THREE.Vector3(-w/2, 0, -d/2), new THREE.Vector3(w/2, h, d/2));
    for (const [key, part] of build.mounted) {
      const box = worldBoxMm(part);
      expect(envelope.containsBox(box), key).toBe(true);
      if (key.startsWith('socket_psu')) expect(box.max.y).toBeLessThan(chamber.max.y);
      else expect(box.min.y, key).toBeGreaterThan(chamber.max.y);
    }
    const board = build.byCategory.get('mobo')!;
    const gpu = board.getObjectByName('socket_gpu_pcie')!;
    const seat = build.caseRoot.getObjectByName('socket_gpu_pcie')!;
    expect(gpu.getWorldPosition(new THREE.Vector3()).distanceTo(seat.getWorldPosition(new THREE.Vector3()))).toBeLessThan(1e-6);
  });

it.each(['sf1000', 'loki-1000-sfxl'])('seats %s against the Terra SFX plate between both flanges', async psu => {
  const { caseRoot, byCategory } = await mountBuild('fractal-design-terra', { psu });
  const unit = byCategory.get('psu')!;
  const plate = worldBoxMm(caseRoot.getObjectByName('SFX_cradle')!);
  const center = plate.getCenter(new THREE.Vector3());
  const datum = unit.getObjectByName('mate_primary')!.getWorldPosition(new THREE.Vector3()).multiplyScalar(1000);
  expect(datum.x).toBeCloseTo(center.x, 2);
  expect(datum.z).toBeCloseTo(center.z, 2);
  expect(datum.y).toBeCloseTo(plate.min.y, 2);
  const body = worldBoxMm(unit);
  const flange = caseRoot.getObjectByName('PSU_flange') as THREE.Mesh;
  const vertices = flange.geometry.attributes.position;
  const point = new THREE.Vector3();
  for (let i = 0; i < vertices.count; i++) {
    point.fromBufferAttribute(vertices, i).applyMatrix4(flange.matrixWorld).multiplyScalar(1000);
    expect(point.z < body.min.z || point.z > body.max.z).toBe(true);
  }
  if (psu === 'sf1000') {
    const plug = worldBoxMm(caseRoot.getObjectByName('Angled_AC_plug')!);
    const inlet = worldBoxMm(unit.getObjectByName('R01_AC_인렛')!);
    expect(plug.min.y).toBeCloseTo(inlet.max.y, 1);
    for (const axis of ['x', 'z'] as const) {
      expect(plug.getCenter(point)[axis]).toBeCloseTo(inlet.getCenter(new THREE.Vector3())[axis], 1);
    }
  }
});

it('hangs the board sockets on whichever socket_mobo_* holds the board', async () => {
  const itx = (await loadFrames()).get('socket_mobo_itx')!;
  const frameAt = (name: string, x: number) => ({ ...itx, name, position: new THREE.Vector3(x, 0, 0) });
  const mountedHardware = new Map<string, unknown>();
  const host = {
    sockets: new Map(), socketRoot: new THREE.Group(), caseNodes: [], mountOptions: defaults, currentSpineDeltaX: 0,
    caseSocketFrames: new Map(), boardSocketFrames: new Map(), layoutDirty: false, mountedHardware,
    refreshSocketOverlay: () => {},
  } as unknown as SocketAnchorHost;
  const frames = (...names: string[]) => new Map(names.map((name, i) => [name, frameAt(name, i)]));

  // An ATX / mATX-only case still gets its CPU, DIMM and PCIe sockets.
  initSocketAnchors(host, frames('socket_mobo_matx'));
  expect(host.sockets.get('socket_cooler_cpu')?.parentSocket).toBe('socket_mobo_matx');
  expect(host.sockets.has('socket_gpu_pcie')).toBe(true);
  initSocketAnchors(host, frames('socket_mobo_matx', 'socket_mobo_atx'));
  expect(boardAnchorId(host)).toBe('socket_mobo_atx');

  // ITX is the default of a case with several, until a board sits elsewhere.
  initSocketAnchors(host, frames('socket_mobo_atx', 'socket_mobo_itx'));
  expect(host.sockets.get('socket_dimm_1')!.parentSocket).toBe('socket_mobo_itx');
  const before = host.sockets.get('socket_dimm_1')!.anchor.position.x;
  mountedHardware.set('socket_mobo_atx', {});
  const board = await loadModel(getCatalogItem('atx-x870e')!.glbUrl!);
  const stray = new THREE.Object3D();
  stray.name = 'socket_mobo_atx';
  board.add(stray);
  setBoardFrames(host, board);
  expect(host.sockets.get('socket_dimm_1')!.parentSocket).toBe('socket_mobo_atx');
  expect(host.sockets.get('socket_dimm_1')!.anchor.position.x).toBeLessThan(before - 0.5);
  expect(host.boardSocketFrames.has('socket_mobo_atx')).toBe(false);

  initSocketAnchors(host, frames('socket_gpu_pcie'));
  expect(host.sockets.has('socket_cooler_cpu')).toBe(false);
});
