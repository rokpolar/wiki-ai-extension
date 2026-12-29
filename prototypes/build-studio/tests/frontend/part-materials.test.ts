import { readFileSync } from 'node:fs';
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { describe, expect, it, vi } from 'vitest';
import { applyAioTubeFinish, buildAioCoolantTubes } from '../../src/engine/assembly/aioBuilder';
import {
  clearMountedHardware, loadPooledHardwareGlb, mountPooledGlb, mountProcedural, resolveMountFinishId, type HardwareMountHost,
} from '../../src/engine/assembly/hardwareMounter';
import { PART_FINISH_OVERRIDES, buildProceduralPart } from '../../src/engine/assembly/proceduralHardware';
import type { AluminumGrainSet, MountedHardwareEntry, PlannedMount } from '../../src/engine/core/engineInternals';
import { fitRadiatorFan } from '../../src/engine/assembly/radiatorFan';
import { getCatalogItem } from '../../src/engine/domain/hardwareCatalog';
import { UNIVERSAL_FAN_COOLER_FINISHES, resolvePartFinish } from '../../src/engine/domain/partFinishes';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import type { CaseFinishSpec, HardwareCatalogItem, MountOptions, StudioConfig } from '../../src/engine/domain/types';
import { applyPartFinishToGroup } from '../../src/engine/rendering/partMaterials';
import { CAVITY_CLOSED_FACTOR } from '../../src/engine/rendering/interiorLighting';
import { isFanRailOffsetOnlyChange } from '../../src/engine/StudioEngine';
import { mountProduction } from './production-scene';
import { createHeadlessStudioEngine } from './studioEngineFixture';

const WHITE = UNIVERSAL_FAN_COOLER_FINISHES.find((f) => f.id === 'arctic-white')!;
const BLACK = UNIVERSAL_FAN_COOLER_FINISHES.find((f) => f.id === 'matte-black')!;
const SILVER = UNIVERSAL_FAN_COOLER_FINISHES.find((f) => f.id === 'anodized-silver')!;
const AUTHORED = '#5a7896'; // bright enough not to count as coated metal

const partItem = (category: HardwareCatalogItem['category'], extra: Partial<HardwareCatalogItem> = {}) =>
  ({ id: `test-${category}`, name: 'Test', brand: 'Test', category, specs: {}, ...extra }) as HardwareCatalogItem;
const fan = partItem('fan_top');
const cooler = partItem('cooler');
const aio = partItem('cooler', { coolerStyle: 'aio' });

const mat = (name: string, extra: THREE.MeshStandardMaterialParameters = {}) =>
  new THREE.MeshStandardMaterial({ name, color: AUTHORED, metalness: 0.3, roughness: 0.5, ...extra });
function part(...materials: THREE.Material[]): THREE.Group {
  const group = new THREE.Group();
  for (const material of materials) group.add(new THREE.Mesh(new THREE.BoxGeometry(0.01, 0.01, 0.01), material));
  return group;
}
const materialsOf = (root: THREE.Object3D) => {
  const found: THREE.MeshStandardMaterial[] = [];
  root.traverse((node) => { if (node instanceof THREE.Mesh) found.push(...[node.material].flat()); });
  return found;
};
const colorOf = (material: THREE.MeshStandardMaterial) => `#${material.color.getHexString()}`;
/** Colour of each material name after painting. */
function painted(names: string[], item: HardwareCatalogItem, finish: CaseFinishSpec, category = item.category as Parameters<typeof applyPartFinishToGroup>[3]) {
  const group = part(...names.map((name) => mat(name)));
  applyPartFinishToGroup(group, item, finish, category);
  return Object.fromEntries(materialsOf(group).map((m) => [m.name, colorOf(m)]));
}

function mountHost(partFinishes: StudioConfig['partFinishes'], fanSlots?: MountOptions['fanSlots']) {
  const ids = ['socket_fan_top_1', 'socket_fan_top_2', 'socket_fan_rear_1', 'socket_fan_front_1', 'socket_cooler_cpu', 'socket_rad_top'];
  return {
    sockets: new Map(ids.map((id) => [id, { id, anchor: new THREE.Group(), frame: {}, basePosition: new THREE.Vector3() }])),
    mountedHardware: new Map(), mountMeta: new Map(), glbHardwarePool: new Map(), boardSocketFrames: new Map(),
    mountOptions: { ...DEFAULT_STUDIO_CONFIG.mountOptions, fanSlots }, rgbEnabled: true, partFinishes,
    fanTopItem: null, sharedEngineTextures: undefined, sandboxPreview: null, layoutDirty: false,
    setBoardFrames: () => undefined, syncSocketAnchors: () => undefined,
  } as unknown as HardwareMountHost;
}
const mountOf = (socketId: string, item: HardwareCatalogItem, isAioRadiator = false): PlannedMount =>
  ({ socketId, item, kind: isAioRadiator ? 'aio_radiator' : item.category, isAioRadiator });

describe('applyPartFinishToGroup', () => {
  it('paints the named zones and leaves everything fixed alone', () => {
    const badge = mat('SFF_Badge', { map: new THREE.Texture() });
    const texturedPrimary = mat('SFF_Part_Primary', { map: new THREE.Texture() });
    const fixed = [
      mat('SFF_Part_Fixed_Hub'), mat('SFF_Case_Fixed_Trim'), mat('SFF_LED_ARGB'), mat('SFF_LED_Fixed_Power'),
      mat('SFF_Copper_Pipe'), mat('SFF_Plastic_Matte_Rubber'), mat('SFF_Alu_Anodized_Nickel'), badge,
      mat('Vendor_Ring_Frame'), new THREE.MeshBasicMaterial({ name: 'SFF_Part_Primary' }),
    ];
    const group = part(mat('SFF_Part_Primary'), mat('SFF_Part_Secondary'), mat('SFF_Part_Accent'), texturedPrimary, ...fixed);
    const item = partItem('cooler', { fixedParts: [{ role: 'ring', hex: '#ffffff', materialMatch: ['vendor_RING', ' '] }] });
    const owned = applyPartFinishToGroup(group, item, WHITE, 'cooler');
    const after = materialsOf(group);
    expect(after.slice(0, 4).map(colorOf)).toEqual([WHITE.albedoHex, WHITE.secondaryHex, WHITE.railHex, WHITE.albedoHex]);
    expect(after.slice(4)).toEqual(fixed);
    after.slice(4).forEach((m, i) => expect(m).toBe(fixed[i]));
    expect(new Set(owned)).toEqual(new Set(after.slice(0, 4)));
  });

  it('recognizes the material names of existing GLBs', () => {
    expect(painted(['SFF_Plastic_Matte_Frame', 'SFF_Plastic_Matte_Rotor', 'Ivory', 'Sterrox', 'Silicone'], fan, WHITE)).toEqual({
      SFF_Plastic_Matte_Frame: WHITE.albedoHex, SFF_Plastic_Matte_Rotor: WHITE.secondaryHex,
      Ivory: WHITE.albedoHex, Sterrox: WHITE.secondaryHex, Silicone: AUTHORED,
    });
    const names = ['SFF_Heatsink_Fin_Black', 'Black satin', 'SFF_Copper_Pipe', 'tin', 'SFF_Steel_Powder_Mark'];
    for (const category of ['cooler', 'aio_radiator'] as const) {
      expect(painted(names, cooler, WHITE, category)).toEqual({
        SFF_Heatsink_Fin_Black: WHITE.albedoHex, 'Black satin': WHITE.albedoHex,
        SFF_Copper_Pipe: AUTHORED, tin: AUTHORED, SFF_Steel_Powder_Mark: AUTHORED,
      });
    }
  });

  it('coats copper only for a plated finish or a cooler sold in bare copper', () => {
    expect(painted(['Copper'], cooler, BLACK).Copper).toBe(AUTHORED);
    expect(painted(['Copper'], cooler, SILVER).Copper).toBe(SILVER.albedoHex);
    expect(painted(['Copper'], partItem('cooler', { defaultFinish: 'full-copper' }), BLACK).Copper).toBe(BLACK.albedoHex);
  });

  it('gives a material shared by frame and rotor one clone per zone', () => {
    const shared = mat('SFF_Heatsink_Fin_Black');
    const group = part(shared, shared);
    const rotor = part(shared, shared);
    rotor.name = 'fan_rotor_1';
    group.add(rotor);
    expect(applyPartFinishToGroup(group, aio, WHITE, 'aio_radiator')).toHaveLength(2);
    expect(materialsOf(group).map(colorOf)).toEqual([WHITE.albedoHex, WHITE.albedoHex, WHITE.secondaryHex, WHITE.secondaryHex]);
    expect(colorOf(shared)).toBe(AUTHORED);
  });

  it('keeps plastic matte, fins metallic and the baked shader callbacks', () => {
    const satin: CaseFinishSpec = { ...SILVER, metalness: 0.35, roughness: 0.3 };
    const plastic = mat('SFF_Plastic_Matte_Frame');
    plastic.onBeforeCompile = vi.fn();
    const group = part(plastic, mat('SFF_Heatsink_Fin_Black'));
    applyPartFinishToGroup(group, cooler, satin, 'cooler');
    const [frame, fin] = materialsOf(group);
    expect([frame.metalness, frame.roughness]).toEqual([0.18, 0.42]);
    expect([fin.metalness, fin.roughness]).toEqual([0.45, 0.3]);
    expect(frame.onBeforeCompile).toBe(plastic.onBeforeCompile);
  });
});

describe('mounting with a finish', () => {
  it('mounts the pooled GLB itself for a native finish', () => {
    expect(resolvePartFinish(fan, 'default')).toBeNull();
    expect(resolvePartFinish(partItem('fan_top', { finishes: [BLACK, WHITE] }), BLACK.id)).toBeNull();
    const pooled = part(mat('SFF_Part_Primary'));
    const host = mountHost({ fan_top: 'default' });
    mountPooledGlb(host, mountOf('socket_fan_top_1', fan), pooled);
    expect(host.mountedHardware.get('socket_fan_top_1')).toMatchObject({ ownedMaterials: [] });
    expect(host.mountedHardware.get('socket_fan_top_1')!.group).toBe(pooled);
  });

  it('never writes to the pool and disposes each owned material once', () => {
    const led = mat('SFF_LED_ARGB', { emissive: '#ffffff' });
    const pooled = part(mat('SFF_Part_Primary'), mat('SFF_Part_Secondary'), led);
    const pool = materialsOf(pooled);
    const before = pool.map((m) => JSON.stringify(m.toJSON()));
    const freed = vi.fn();
    pool.forEach((m) => m.addEventListener('dispose', freed));
    const host = mountHost({ fan_top: 'arctic-white' });
    mountPooledGlb(host, mountOf('socket_fan_top_1', fan), pooled);
    const { group, ownedMaterials } = host.mountedHardware.get('socket_fan_top_1')!;
    expect(new Set(ownedMaterials)).toEqual(new Set(materialsOf(group)));
    expect(ownedMaterials).toHaveLength(3);
    expect(pool.some((m) => ownedMaterials!.includes(m))).toBe(false);
    const disposed = vi.fn();
    ownedMaterials!.forEach((m) => m.addEventListener('dispose', disposed));
    clearMountedHardware(host.mountedHardware, host.mountMeta, undefined);
    expect(disposed).toHaveBeenCalledTimes(3);
    expect(freed).not.toHaveBeenCalled();
    expect(materialsOf(pooled)).toEqual(pool);
    expect(pool.map((m) => JSON.stringify(m.toJSON()))).toEqual(before);
  });

  it('prefers the socket finish and falls back only in the top and rear zones', () => {
    const finishes = { fan_top: 'arctic-white', fan_rear: 'anodized-silver', cooler: 'matte-black' };
    const host = mountHost(finishes, { socket_fan_top_2: { finishId: 'matte-black' } });
    const id = (socket: string, item = fan, rad = false) => resolveMountFinishId(host, mountOf(socket, item, rad));
    expect(id('socket_fan_top_1')).toBe('arctic-white');
    expect(id('socket_fan_top_2')).toBe('matte-black');
    expect(id('socket_fan_rear_1')).toBe('anodized-silver');
    for (const zone of ['front', 'bottom', 'side']) expect(id(`socket_fan_${zone}_1`)).toBe('default');
    expect(id('socket_rad_top', aio, true)).toBe('matte-black');
    expect(resolveMountFinishId(mountHost(finishes, { socket_fan_front_1: { finishId: 'matte-black' } }),
      mountOf('socket_fan_front_1', fan))).toBe('matte-black');

    const pooled = part(mat('SFF_Part_Primary'));
    const sockets = ['socket_fan_top_1', 'socket_fan_top_2', 'socket_fan_front_1'];
    for (const socket of sockets) mountPooledGlb(host, mountOf(socket, fan), pooled);
    expect(sockets.map((s) => colorOf(materialsOf(host.mountedHardware.get(s)!.group)[0])))
      .toEqual([WHITE.albedoHex, BLACK.albedoHex, AUTHORED]);
  });

  it('applies the same rule to procedural fans', () => {
    const host = mountHost({ fan_top: 'arctic-white' }, { socket_fan_top_2: { finishId: 'matte-black' } });
    const frame = (socket: string) => {
      mountProcedural(host, mountOf(socket, fan));
      return colorOf(materialsOf(host.mountedHardware.get(socket)!.group)[0]);
    };
    expect(frame('socket_fan_top_1')).toBe(WHITE.albedoHex);
    expect(frame('socket_fan_top_2')).toBe(BLACK.albedoHex);
    expect(frame('socket_fan_front_1')).toBe(colorOf(materialsOf(buildProceduralPart('fan_top', fan, true))[0]));
  });

  it('keeps the legacy copper edition of procedural coolers', () => {
    const built = buildProceduralPart('cooler', partItem('cooler'), false, { cooler: 'copper-edition' });
    expect(materialsOf(built).map(colorOf)).toContain(PART_FINISH_OVERRIDES['copper-edition']!.bodyHex);
    expect(materialsOf(built).map(colorOf)).toContain('#d17c4c'); // copper pipes
  });

  it('paints both the block and the radiator of an AIO', () => {
    const host = mountHost({ cooler: 'arctic-white', fan_top: 'matte-black' });
    mountPooledGlb(host, mountOf('socket_cooler_cpu', aio), part(mat('SFF_Plastic_Matte_Frame')));
    mountPooledGlb(host, mountOf('socket_rad_top', aio, true), part(mat('SFF_Heatsink_Fin_Black')));
    for (const socket of ['socket_cooler_cpu', 'socket_rad_top']) {
      expect(colorOf(materialsOf(host.mountedHardware.get(socket)!.group)[0])).toBe(WHITE.albedoHex);
    }
  });
});

describe('AIO hoses', () => {
  const sleeves = (root: THREE.Object3D) => [...new Set(materialsOf(root).filter((m) => m.name === 'aio_tube_sleeve').map(colorOf))];

  it('follow the selected cooler finish through the engine', async () => {
    const { context } = await mountProduction('ncase-m2-round', { cooler: 'krakencore240' });
    const { engine } = createHeadlessStudioEngine();
    const e = engine as unknown as {
      config: StudioConfig; selection: Record<string, string | null>; epdmSleeveTex: THREE.Texture;
      aioTubeRoot: THREE.Group; rebuildAioTubes(c: typeof context): void;
    };
    e.epdmSleeveTex = new THREE.Texture();
    e.selection.cooler = 'krakencore240';
    const rebuilt = (finishId?: string) => {
      e.config = { ...e.config, partFinishes: finishId ? { cooler: finishId } : {} };
      context.previous = undefined;
      e.rebuildAioTubes(context);
      return sleeves(e.aioTubeRoot);
    };
    expect(getCatalogItem('krakencore240')).toBeTruthy();
    expect(rebuilt()).toEqual(['#15181e']);
    expect(rebuilt('arctic-white')).toEqual(['#dce0e8']);

    // A white AIO goes dark, and a native finish keeps its white sleeves.
    context.previous = undefined;
    const white = buildAioCoolantTubes(context, 'carbon-black', e.epdmSleeveTex as THREE.CanvasTexture, true);
    applyAioTubeFinish(white, null);
    expect(sleeves(white)).toEqual(['#dce0e8']);
    applyAioTubeFinish(white, BLACK);
    expect(sleeves(white)).toEqual(['#15181e']);
  }, 60_000);
});

describe('engine updates', () => {
  it('remounts when a category or a single socket changes colour', () => {
    const options = { ...DEFAULT_STUDIO_CONFIG.mountOptions, fanSlots: { socket_fan_top_1: { railOffsetMm: 5 } } };
    const colored = { ...options, fanSlots: { socket_fan_top_1: { railOffsetMm: 5, finishId: 'matte-black' } } };
    expect(isFanRailOffsetOnlyChange(options, colored)).toBe(false);
    const setBuildSelection = vi.fn();
    const { engine } = createHeadlessStudioEngine({ config: { mountOptions: options }, setBuildSelection });
    engine.updateConfig({ mountOptions: colored });
    expect(setBuildSelection).toHaveBeenCalledTimes(1);
    engine.updateConfig({ partFinishes: { cooler: 'arctic-white' } });
    expect(setBuildSelection).toHaveBeenCalledTimes(2);
  });
});

describe('real production GLBs', () => {
  const seedText = readFileSync('backend/data/sffwiki_seed.json', 'utf8');
  const seedItems = new Map<string, HardwareCatalogItem>();
  JSON.parse(seedText, (_key, value) => {
    if (value && typeof value === 'object' && typeof value.id === 'string' && value.glbUrl) seedItems.set(value.id, value);
    return value;
  });
  const grain = { map: new THREE.Texture(), bumpMap: new THREE.Texture(), roughnessMap: new THREE.Texture() };

  /** Loads a file the way the engine does, tone normalization and batching included. */
  async function load(file: string, item: HardwareCatalogItem): Promise<THREE.Group> {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
      .mockImplementation(async () => new Response(readFileSync(`public/models/${file}.glb`)));
    try {
      return await loadPooledHardwareGlb({
        gltfLoader: new GLTFLoader().setMeshoptDecoder(MeshoptDecoder), glbHardwarePool: new Map(),
        glbLoadingPromises: new Map(), aluGrain: grain as unknown as AluminumGrainSet,
        sharedEngineTextures: new Set(), disposed: false,
      }, item, { urlOverride: `/models/${file}.glb` });
    } finally {
      fetchSpy.mockRestore();
    }
  }

  /** Every look a material name ends up with; `null` entries kept their pooled material. */
  async function repaint(file: string, item: HardwareCatalogItem, finish: CaseFinishSpec) {
    const pooled = await load(file, item);
    const pool = new Set<THREE.Material>(materialsOf(pooled));
    const before = [...pool].map((m) => JSON.stringify(m.toJSON()));
    const group = pooled.clone(true);
    const owned = applyPartFinishToGroup(group, item, finish, item.category);
    expect([...pool].map((m) => JSON.stringify(m.toJSON()))).toEqual(before);
    const looks = new Map<string, Array<THREE.MeshStandardMaterial | null>>();
    for (const m of new Set(materialsOf(group))) {
      looks.set(m.name, [...(looks.get(m.name) ?? []), pool.has(m) ? null : m]);
    }
    return { owned, looks, colors: (name: string) => looks.get(name)?.map((m) => m && colorOf(m)) };
  }

  const seeded = (id: string, finishId: string) => {
    const item = seedItems.get(id)!;
    return [item, resolvePartFinish(item, finishId)!] as const;
  };
  const expectMatte = (looks: Array<THREE.MeshStandardMaterial | null>) => {
    for (const m of looks) {
      expect(m!.metalness).toBeLessThanOrEqual(0.18);
      expect(m!.roughness).toBeGreaterThanOrEqual(0.42);
    }
  };

  it('PA120: paints the PPS fan frame', async () => {
    const [item, finish] = seeded('pa120-mini', 'white');
    const { looks, colors } = await repaint('PA120', item, finish);
    expect(colors('PPS')).toEqual([finish.secondaryHex]);
    expectMatte(looks.get('PPS')!);
    expect(colors('Fin')).toEqual([finish.albedoHex]);
    for (const name of ['Ni', 'tin', 'steel', 'void']) expect(colors(name), name).toEqual([null]);
  });

  it.each(['black', 'white'])('AXP90-X47: paints the Claret fan frame and the copper in %s', async (finishId) => {
    const [item, finish] = seeded('axp90-x47-cu', finishId);
    const { looks, colors } = await repaint('AXP90-X47', item, finish);
    expect(colors('Claret')).toEqual([finish.secondaryHex]);
    expect(colors('Orange')).toEqual([finish.secondaryHex]);
    expectMatte([...looks.get('Claret')!, ...looks.get('Orange')!]);
    expect(colors('Copper')).toEqual([finish.albedoHex]);
    for (const name of ['Ni', 'Pad', 'Badge']) expect(colors(name), name).toEqual([null]);
  });

  it('NH-U12A: the Classic Brown fan frame is brown plastic, not silver metal', async () => {
    const [item, finish] = seeded('nh-u12a-chromax-black', 'classic-brown');
    const { looks, colors } = await repaint('NH-U12A-chromax-black', item, finish);
    expect(colors('SFF_Plastic_Matte_Frame')).toEqual([finish.secondaryHex]);
    expectMatte(looks.get('SFF_Plastic_Matte_Frame')!);
    // The fins are silver metal; the same material on the rotors is the blades.
    const [fins, blades] = [finish.albedoHex, finish.secondaryHex]
      .map((hex) => looks.get('SFF_Heatsink_Fin_Black')!.filter((m) => colorOf(m!) === hex));
    expect(fins[0]!.metalness).toBe(finish.metalness);
    expectMatte(blades);
    expect(blades.length).toBeGreaterThan(0);
  });

  it('NF-A12x25: never paints the bearing metal inside the rotor', async () => {
    const [item, finish] = seeded('nf-a12x25-brown', 'chromax-black');
    const { looks, colors } = await repaint('NF-A12x25', item, finish);
    for (const name of ['Steel', 'Brass', 'Silicone']) expect(colors(name), name).toEqual([null]);
    expect(colors('Ivory')).toEqual([finish.albedoHex]);
    expect(colors('Sterrox')).toEqual([finish.secondaryHex]);
    expectMatte([...looks.get('Ivory')!, ...looks.get('Sterrox')!]);
  });

  it('NH-D12L: recolours black-coated heatpipes, but not the bright coldplate', async () => {
    for (const finish of [seeded('nh-d12l', 'classic-brown')[1], WHITE]) {
      const { colors } = await repaint('NH-D12L-chromax-black', seedItems.get('nh-d12l')!, finish);
      expect(colors('SFF_Copper_Pipe')).toEqual([finish.albedoHex]);
      expect(colors('SFF_Alu_Anodized_Nickel')).toEqual([null]);
    }
  });

  it('Phanteks T30: paints frame and blades, keeps rubber and steel', async () => {
    const [item, finish] = seeded('phanteks-t30', 'arctic-white');
    const { looks, colors } = await repaint('Phanteks-T30-120', item, finish);
    expect(colors('SFF_Plastic_Matte_Frame')).toEqual([finish.albedoHex]);
    expect(colors('SFF_Plastic_Matte_LCP_Graphite')).toEqual([finish.secondaryHex]);
    expectMatte([...looks.get('SFF_Plastic_Matte_Frame')!, ...looks.get('SFF_Plastic_Matte_LCP_Graphite')!]);
    for (const name of ['SFF_Case_Fixed_Rubber', 'SFF_Steel_Powder_Satin', 'SFF_Plastic_Matte_IC_Package']) {
      expect(colors(name), name).toEqual([null]);
    }
  });

  it.each([
    ['TCreate-Black', 'ram', ['Anodized aluminium'], ['Solder mask', 'IC', 'Contacts']],
    ['TCreate-White', 'ram', ['Anodized aluminium'], ['Solder mask', 'IC', 'Contacts']],
    ['TridentZ5', 'ram', ['Anodized black', 'Ridge', 'gun'], ['PCB', 'IC', 'Au', 'Contacts', 'Brush', 'Light guide']],
    ['B850-I', 'mobo', ['alloy'], ['PCB', 'IC', 'Au', 'Ni', 'tin', 'PPS', 'gun', 'LGA', 'Prism', 'IO']],
    ['RTX5090FE', 'gpu', ['Titanium', 'Fins'], ['PCB', 'IC', 'Au', 'Ni', 'ink', 'Glow', 'steel', 'PPS']],
  ] as const)('%s: paints its body and no electronics', async (file, category, body, fixed) => {
    const { owned, colors } = await repaint(file, partItem(category), SILVER);
    expect(owned.length).toBeGreaterThan(0);
    for (const name of body) expect(colors(name), name).toContain(SILVER.albedoHex);
    for (const name of fixed) expect(new Set(colors(name)), name).toEqual(new Set([null]));
  });
});

describe('mount lifecycle', () => {
  it('clones authored reflections, not the ones dimmed by a closed case', () => {
    const source = mat('SFF_Part_Primary', { envMapIntensity: 1.15 });
    const pooled = part(source);
    const environment = new THREE.Texture();
    const scene = new THREE.Scene();
    scene.environment = environment;
    const socket = 'socket_fan_top_1';
    const { engine } = createHeadlessStudioEngine({
      scene, caseNodes: [{ object: new THREE.Group() }], isolatedUuid: null, isCurrentlyXray: false,
      cavityDirty: true, cavityShell: {}, caseMaterials: null,
      sockets: new Map([[socket, { id: socket, anchor: new THREE.Group(), frame: {}, basePosition: new THREE.Vector3() }]]),
    });
    const e = engine as unknown as {
      config: StudioConfig; currentSideOpen: number; mountedHardware: Map<string, MountedHardwareEntry>;
      mountHost: HardwareMountHost; clearMountedHardware(): void; updateCavityLighting(): void;
    };
    const mounted = () => materialsOf(e.mountedHardware.get(socket)!.group)[0];
    // The synchronous path of `setBuildSelection`: clear, then mount from the pool.
    const remount = (finishId: string) => {
      e.config = { ...e.config, partFinishes: { fan_top: finishId } };
      e.clearMountedHardware();
      mountPooledGlb(e.mountHost, mountOf(socket, fan), pooled);
      e.updateCavityLighting();
    };
    remount('default');
    expect(mounted()).toBe(source);
    expect(source.envMapIntensity).toBeCloseTo(CAVITY_CLOSED_FACTOR);

    remount('arctic-white');
    expect(mounted()).not.toBe(source);
    expect(mounted().envMapIntensity).toBeCloseTo(CAVITY_CLOSED_FACTOR);
    e.currentSideOpen = 1;
    e.updateCavityLighting();
    for (const m of [mounted(), source]) expect([m.envMap, m.envMapIntensity]).toEqual([null, 1.15]);
  });

  it('disposes the shared blade geometry of a slim replacement fan once', () => {
    const group = new THREE.Group();
    for (const [name, z] of [['SickleFlow_frame', 0.06], ['Opal_blade', 0.06], ['rear_fan', -0.06]] as const) {
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(0.01, 0.01, 0.01), mat(name));
      mesh.name = name;
      mesh.position.set(0, 0.04, z);
      group.add(mesh);
    }
    fitRadiatorFan(group, 12);
    const slim = group.getObjectByName('Slim_120x12')!;
    const meshes: THREE.Mesh[] = [];
    slim.traverse((node) => { if (node instanceof THREE.Mesh) meshes.push(node); });
    const geometries = new Set(meshes.map((mesh) => mesh.geometry));
    expect(geometries.size).toBeLessThan(meshes.length);
    const disposed = vi.fn();
    geometries.forEach((g) => g.addEventListener('dispose', disposed));
    clearMountedHardware(new Map([['socket_rad_top', { group, pooled: true }]]), new Map(), undefined);
    expect(disposed).toHaveBeenCalledTimes(geometries.size);
  });
});
