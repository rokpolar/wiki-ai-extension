import { enclosingCenter } from '../../src/engine/simulation/rotorCircle';
import { loadModel, mountBuild } from './datum-scene';
import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { buildProceduralPart } from '../../src/engine/assembly/proceduralHardware';
import { HARDWARE_CATALOG } from '../../src/engine/domain/hardwareCatalog';
import { cloneRgbConfig } from '../../src/engine/domain/presets';
import {
  FAN_BASE_RPM,
  FanAnimator,
  collectRotorNodes,
  detectSpinAxis,
  stepFanAngle,
  stepRpmFactor,
} from '../../src/engine/simulation/fanAnimator';
import { RgbController, breathingScale, rainbowHex, resolveZonePresentation } from '../../src/engine/simulation/rgbController';
import {
  PowerButtonController,
  applyPowerLedMaterials,
  discoverOrAttachPowerButton,
} from '../../src/engine/simulation/systemPowerAndRgb';
import type { RgbConfig } from '../../src/engine/domain/types';

const mount = { fanTopDirection: 'exhaust' as const, fanRearDirection: 'exhaust' as const };

function rgb(patch: Partial<RgbConfig> = {}): RgbConfig {
  return { ...cloneRgbConfig(), ...patch, zones: patch.zones ?? cloneRgbConfig().zones };
}

function ledMesh(zone?: string): { mesh: THREE.Mesh; material: THREE.MeshStandardMaterial } {
  const material = new THREE.MeshStandardMaterial({
    color: '#445566',
    emissive: '#445566',
    emissiveIntensity: 2,
  });
  material.userData.isRgb = true;
  material.userData.rgbIntensity = 2;
  material.userData.rgbColor = '#445566';
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.01, 0.04), material);
  if (zone) mesh.userData.rgbZone = zone;
  return { mesh, material };
}

describe('FanAnimator', () => {
  it('spins authored rotors with dt and leaves placeholders stationary', async () => {
    const fanItem = HARDWARE_CATALOG.find((item) => item.category === 'fan_top')!;
    const procedural = buildProceduralPart('fan_top', fanItem, true);
    expect(collectRotorNodes(procedural)).toHaveLength(0);
    const classic = await loadModel('/models/NF-A12x25.glb');
    expect(detectSpinAxis(classic.getObjectByName('Rotor')!)).toBe('y');

    const named = new THREE.Group();
    const explicit = new THREE.Group();
    explicit.name = 'fan_rotor_2';
    explicit.add(new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.09, 0.004)));
    named.add(explicit);

    const animator = new FanAnimator();
    animator.rescan([
      { object: classic, kind: 'fan_top', socketId: 'socket_fan_top_1' },
      { object: named, kind: 'psu', socketId: 'socket_psu_sfx' },
    ]);
    expect(animator.handles.map((fan) => fan.rpm)).toEqual([FAN_BASE_RPM.fan_top, FAN_BASE_RPM.psu]);
    expect(animator.handles[1].axis).toBe('z');

    animator.primeSpin(1);
    const node = animator.handles[0].node;
    const first = node.quaternion.clone();
    animator.update(0.02, true, mount);
    const second = node.quaternion.clone();
    animator.update(0.02, true, mount);
    expect(second.angleTo(first)).toBeGreaterThan(0);
    expect(node.quaternion.angleTo(second)).toBeGreaterThan(0);
    expect(stepFanAngle(1200, 1, 0.04, 1)).toBeCloseTo(stepFanAngle(1200, 1, 0.02, 1) * 2);

    animator.update(0.016, true, { fanTopDirection: 'intake', fanRearDirection: 'exhaust' });
    expect(animator.handles[0].direction).toBe(1);
    expect(animator.handles[1].direction).toBe(1);
  });

  it('ramps to full speed while powered on and coasts to zero when powered off', () => {
    let factor = 0;
    for (let elapsed = 0; elapsed < 1.2; elapsed += 0.05) factor = stepRpmFactor(factor, true, 0.05);
    expect(factor).toBeCloseTo(1, 5);
    for (let elapsed = 0; elapsed < 1.8; elapsed += 0.05) factor = stepRpmFactor(factor, false, 0.05);
    expect(factor).toBeCloseTo(0, 5);

    const host = new THREE.Group();
    host.add(new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.025, 0.12)));
    const animator = new FanAnimator();
    animator.rescan([{ object: host, kind: 'gpu', socketId: 'socket_gpu_pcie' }]);
    expect(animator.handles).toHaveLength(0);
    expect(host.children).toHaveLength(1);
    animator.primeSpin(1);
    expect(animator.update(0.016, true, mount)).toBe(true);
    animator.primeSpin(0);
    expect(animator.update(0.016, false, mount)).toBe(false);
    expect(animator.rpmFactor).toBe(0);
  });
});

describe('RgbController', () => {
  it('resolves sync and individual colors, breathes, cycles rainbow, and goes dark when power is off', () => {
    const ram = ledMesh();
    const gpu = ledMesh();
    gpu.mesh.position.set(0.2, 0.1, -0.05);
    const controller = new RgbController(1);
    controller.sync([
      { object: ram.mesh, zone: 'ram' },
      { object: gpu.mesh, zone: 'gpu' },
    ]);

    const synced = rgb({ mode: 'sync', effect: 'static', syncColor: '#ff00aa', brightness: 1 });
    synced.zones.ram.color = '#00ff00';
    controller.update(0, { powerOn: true, rgbEnabled: true, rgb: synced });
    expect(ram.material.emissive.getHexString()).toBe('ff00aa');
    expect(gpu.material.emissive.getHexString()).toBe('ff00aa');
    expect(ram.material.emissiveIntensity).toBeCloseTo(2);

    const individual = rgb({ mode: 'individual', effect: 'static', brightness: 2 });
    individual.zones.ram = { enabled: true, color: '#00ff00' };
    individual.zones.gpu = { enabled: false, color: '#0000ff' };
    controller.update(0, { powerOn: true, rgbEnabled: true, rgb: individual });
    expect(ram.material.emissive.getHexString()).toBe('00ff00');
    expect(ram.material.emissiveIntensity).toBeCloseTo(4);
    expect(gpu.material.emissiveIntensity).toBe(0);

    const breathing = rgb({ mode: 'sync', effect: 'breathing', syncColor: '#7ee7ff', brightness: 1 });
    controller.update(0, { powerOn: true, rgbEnabled: true, rgb: breathing });
    const atStart = ram.material.emissiveIntensity;
    controller.update(0.45, { powerOn: true, rgbEnabled: true, rgb: breathing });
    expect(ram.material.emissiveIntensity).not.toBeCloseTo(atStart, 2);
    expect(breathingScale(0.45)).not.toBeCloseTo(breathingScale(0), 2);

    const wave = rgb({ mode: 'individual', effect: 'rainbow', brightness: 1 });
    controller.update(0, { powerOn: true, rgbEnabled: true, rgb: wave });
    expect(ram.material.emissive.getHexString()).not.toBe(gpu.material.emissive.getHexString());
    expect(rainbowHex(0, 2)).not.toBe(rainbowHex(0, 4));
    expect(resolveZonePresentation(wave, 'ram', 0).color).toBe(rainbowHex(0, 2));

    controller.update(1, { powerOn: false, rgbEnabled: true, rgb: synced });
    expect(ram.material.emissiveIntensity).toBe(0);
    expect(gpu.material.emissiveIntensity).toBe(0);
    expect(controller.getActiveInteriorRgbColors()).toEqual([]);
  });

  it('exposes active interior samples and hides the exterior accent', () => {
    const ram = ledMesh('ram');
    ram.mesh.position.set(0.4, 0.2, 0.1);
    ram.mesh.updateMatrixWorld(true);
    const root = new THREE.Group();
    const shell = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.16, 0.24));
    root.add(shell);
    root.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(root);
    const controller = new RgbController(1);
    controller.attachCaseAccents(root, box);
    expect(root.getObjectByName('case_interior_led_strip')).toBeUndefined();
    expect(root.getObjectByName('case_exterior_led_bar')).toBeUndefined();
    for (const side of ['interior','exterior']) {
      const marker = new THREE.Group();
      marker.name = 'rgb_strip_' + side;
      marker.position.z = side === 'interior' ? -.12 : .12;
      if (side === 'interior') marker.rotation.y = Math.PI;
      root.add(marker);
    }
    controller.attachCaseAccents(root, box);
    controller.sync([{ object: ram.mesh, zone: 'ram' }]);
    controller.update(0, {
      powerOn: true,
      rgbEnabled: true,
      rgb: rgb({ mode: 'sync', effect: 'static', syncColor: '#7ee7ff' }),
    });
    const samples = controller.getActiveInteriorRgbColors();
    expect(samples.some((sample) => sample.zone === 'ram')).toBe(true);
    expect(samples.some((sample) => sample.zone === 'case_interior')).toBe(true);
    expect(samples.some((sample) => sample.zone === 'case_exterior')).toBe(false);
    expect(samples.find((sample) => sample.zone === 'ram')?.color).toBe('#7ee7ff');
    expect(root.getObjectByName('case_interior_led_strip')?.userData.rgbZone).toBe('case_interior');
    expect(root.getObjectByName('case_exterior_led_bar')?.userData.rgbZone).toBe('case_exterior');
  });
});

describe('3D power button', () => {
  it('reuses an authored case_power_button and otherwise seats a front-bezel fallback', () => {
    const authoredRoot = new THREE.Group();
    const authored = new THREE.Group();
    authored.name = 'case_power_button';
    authoredRoot.add(authored);
    const wide = new THREE.Box3(new THREE.Vector3(-0.1, -0.1, -0.1), new THREE.Vector3(0.1, 0.1, 0.1));
    expect(discoverOrAttachPowerButton(authoredRoot, wide)).toBeNull();
    expect(authored.userData.isPowerButton).toBe(true);
    expect(authoredRoot.children).toHaveLength(1);

    const root = new THREE.Group();
    root.add(new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.28, 0.2)));
    root.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(root);
    const button = discoverOrAttachPowerButton(root, box)!;
    expect(button.userData.isPowerButton).toBe(true);
    const ring = button.getObjectByName('power_led_ring') as THREE.Mesh;
    expect((ring.material as THREE.MeshStandardMaterial).name).toBe('SFF_LED_Fixed_Power');
    button.updateWorldMatrix(true, true);
    const position = button.getWorldPosition(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());
    expect(position.z).toBeGreaterThan(center.z);
    expect(position.y).toBeLessThan(center.y);
    expect(position.z).toBeLessThanOrEqual(box.max.z + 0.003);
    expect(position.x).toBeGreaterThan(box.min.x);
    expect(position.x).toBeLessThan(box.max.x);

    const material = new THREE.MeshStandardMaterial();
    applyPowerLedMaterials([material], 1, false);
    const resting = material.emissiveIntensity;
    applyPowerLedMaterials([material], 1, true);
    expect(material.emissiveIntensity).toBeGreaterThan(resting);
    applyPowerLedMaterials([material], 0, true);
    expect(material.emissiveIntensity).toBe(0);
  });

  it('toggles power only for a stationary click on the button', () => {
    const seen: boolean[] = [];
    const control = new PowerButtonController(true, (powerOn) => seen.push(powerOn));
    control.pointerDown(10, 20);
    expect(control.pointerUp(13, 22, true)).toBe(true);
    expect(control.powerOn).toBe(false);
    expect(seen).toEqual([false]);

    control.pointerDown(0, 0);
    expect(control.pointerUp(8, 0, true)).toBe(false);
    expect(control.powerOn).toBe(false);

    control.pointerDown(4, 4);
    expect(control.pointerUp(4, 5, false)).toBe(false);
    expect(seen).toEqual([false]);
  });
});

it('spins both FE intake assemblies in place through rescans and quarter turns', async () => {
  const object = await loadModel('/models/RTX5090FE.glb');
  const animator = new FanAnimator();
  const host = { object, kind: 'gpu' as const, socketId: 'socket_gpu_pcie' };
  animator.rescan([host]);
  animator.primeSpin(1);
  const rotors = animator.handles.map(h => h.node);
  expect(rotors.map(n => n.name)).toEqual(['11__Axial_fan_-1', '16__Axial_fan_1']);
  const bounds = (node: THREE.Object3D) => new THREE.Box3().setFromObject(node, true);
  const initial = rotors.map(bounds);
  for (let turn = 0; turn < 2; turn++) {
    animator.update(Math.PI / 2 / stepFanAngle(FAN_BASE_RPM.gpu, 1, 1, 1), true, mount);
    animator.rescan([host]);
    expect(animator.handles).toHaveLength(2);
    animator.handles.forEach(({ node }, i) => {
      expect(node).toBe(rotors[i]);
      const box = bounds(node);
      expect(box.max.y).toBeLessThan(-.020);
      expect(box.min.y).toBeGreaterThan(-.03674);
      expect(box.min.distanceTo(initial[i].min)).toBeLessThan(.0001);
      expect(box.max.distanceTo(initial[i].max)).toBeLessThan(.0001);
    });
  }
});

it('centers a baked impeller once and ignores similarly named non-rotor parts', () => {
  const host = new THREE.Group();
  const baked = new THREE.Mesh(new THREE.CylinderGeometry(.04, .04, .01, 32).translate(-.05, -.02, .15));
  baked.name = 'Impeller-48';
  const connector = baked.clone();
  connector.name = 'Power-Plastic_Matte_Impeller';
  const shroud = new THREE.Mesh(new THREE.BoxGeometry(.09, .04, .26));
  shroud.name = 'Plastic_Matte_Impeller';
  host.add(baked, connector, shroud);
  const [pivot] = collectRotorNodes(host);
  expect(pivot).toBe(baked.parent);
  pivot.rotateY(Math.PI / 2);
  expect(collectRotorNodes(host).map(n => n.uuid)).toEqual([pivot.uuid]);
  const center = new THREE.Box3().setFromObject(baked, true).getCenter(new THREE.Vector3());
  expect(center.distanceTo(new THREE.Vector3(-.05, -.02, .15))).toBeLessThan(.00001);
});

it.each([5, 7, 9, 11])('recovers an offset shaft from %i asymmetric tips', count => {
  const center = new THREE.Vector2(-.051, .147);
  const tips = Array.from({length: count}, (_, i) => {
    const a = .42 + i * 2 * Math.PI / count;
    return new THREE.Vector2(Math.sin(a), Math.cos(a)).multiplyScalar(.043).add(center);
  });
  expect(enclosingCenter([...tips, ...tips, center]).distanceTo(center)).toBeLessThan(1e-12);
});

const fanModels = [
  ['NH-L12S', 1],
  ['IS-55-Black', 1],
  ['AXP120-X67', 1],
  ['NH-U12A-chromax-black', 2],
  ['KrakenCore240-Rad', 2],
  ['emtek-rtx-3050-storm-x-nano', 1],
  ['msi-rtx-5060-ventus-2x-oc', 2],
  ['sapphire-rx-9060-xt-pulse-oc', 2],
  ['gainward-rtx-5070-ti-phoenix-s', 3],
  ['sapphire-rx-9070-xt-pulse', 3],
  ['NF-A12x25', 1], ['NF-A12x15-chromax-black', 1], ['Phanteks-T30-120', 1], ['NF-A14x25-G2', 1],
  ['SF1000', 1], ['ROG-Loki-1000W', 1], ['Seasonic-Focus-GX-750', 1], ['Seasonic-Focus-GX-850', 1],
  ['Seasonic-Focus-GX-1000', 1], ['Enhance-ENP-7660L', 1], ['TFX-500W', 1],
  ['PA120', 1], ['AXP90-X47', 1], ['NH-D12L-chromax-black', 1], ['NH-L9a-AM5-chromax-black', 1],
  ['AXP90-X53-Black', 1], ['Atmos240-Black-Rad', 2], ['Atmos240-White-Rad', 2],
  ['RTX5090FE', 2], ['MSI-RTX-5080-INSPIRE-3X-OC', 3], ['ROG-Astral-RTX-5090-OC', 4],
  ['ProArt-RTX-4080-SUPER', 3], ['RTX-4000-SFF-Ada', 1], ['Radeon-PRO-W7500', 1],
] as const;

function meshes(root: THREE.Object3D) {
  const list: THREE.Mesh[] = [];
  root.traverse(o => { if (o instanceof THREE.Mesh) list.push(o); });
  return list;
}

function vertices(mesh: THREE.Mesh, visit: (p: THREE.Vector3) => void) {
  const a = mesh.geometry.attributes.position;
  const p = new THREE.Vector3();
  for (let i = 0; i < a.count; i++) visit(p.fromBufferAttribute(a, i).applyMatrix4(mesh.matrixWorld));
}

it.each(fanModels)('checks real rotor sweep and hub alignment on %s', async (stem, count) => {
  const object = await loadModel('/models/' + stem + '.glb');
  object.updateMatrixWorld(true);
  const before = new Map(meshes(object).map(m => [m, m.matrixWorld.clone()]));
  const animator = new FanAnimator();
  const hosts = [{ object, kind: 'gpu' as const, socketId: 'socket_gpu_pcie' }];
  animator.rescan(hosts);
  expect(animator.handles).toHaveLength(count);
  const rotors = animator.handles.map(h => h.node);
  object.traverse(n => {
    if (/fan.*overlay/i.test(n.name) || Object.keys(n.userData).some(k => /fan.*overlay/i.test(k)))
      throw Error('Unexpected fan overlay on ' + n.name);
  });
  const moving = new Set(rotors.flatMap(meshes));
  const housing = new THREE.Box3();
  object.updateMatrixWorld(true);
  expect(meshes(object)).toHaveLength(before.size);
  for (const mesh of meshes(object)) {
    const original = before.get(mesh)!;
    const delta = original.clone().invert().premultiply(mesh.matrixWorld);
    const moved = new THREE.Vector3();
    vertices(mesh, p => {
      if (!moving.has(mesh)) housing.expandByPoint(p);
      if (p.distanceTo(moved.copy(p).applyMatrix4(delta)) >= .000001) throw Error(mesh.name + ' moved during scan');
    });
  }
  if (stem === 'NF-A12x25') expect(rotors[0].name).toBe('Rotor');
  if (stem === 'ROG-Loki-1000W') {
    for (const name of ['Motor', 'ROG_emblem', 'ROG_emblem001', 'ROG_emblem002'])
      expect(moving.has(object.getObjectByName(name) as THREE.Mesh)).toBe(true);
    for (const name of ['Aura_rim', 'Fan_shroud', 'ROG_emblem003'])
      expect(moving.has(object.getObjectByName(name) as THREE.Mesh)).toBe(false);
  }
  const centers: string[] = [];
  const initial = new Map<THREE.Object3D, THREE.Vector2>();
  let drift = 0, outside = 0;
  const rest = rotors.map(node => node.quaternion.clone());
  const axes = ['x','y','z'] as const;
  animator.primeSpin(1);
  for (let step = 0; step < 24; step++) {
    object.updateMatrixWorld(true);
    for (const [index, {node, axis}] of animator.handles.entries()) {
      const angle = Math.min(step, 24-step) * Math.PI / 12;
      expect(node.quaternion.angleTo(rest[index])).toBeCloseTo(angle, 6);
      const direction = new THREE.Vector3();
      direction[axis] = 1;
      direction.transformDirection(node.matrixWorld);
      const spin = axes.find(a => Math.abs(direction[a]) > .999999)!;
      const [u,v] = axes.filter(a => a !== spin);
      expect(spin).toBeDefined();
      const points: THREE.Vector2[] = [];
      const hubs = new Map<THREE.Mesh, THREE.Vector2>();
      for (const mesh of meshes(node)) {
        const start = points.length;
        vertices(mesh, p => {
          outside = Math.max(outside, housing.distanceToPoint(p));
          points.push(new THREE.Vector2(p[u], p[v]));
          if (stem === 'NF-A12x25' && Math.hypot(p.x,p.z) >= .0554) throw Error('Frame contact');
          if (stem === 'SF1000' && (p.y <= -.0305 || p.y >= -.01425 || Math.hypot(p.x,p.z-.05049) >= .0448))
            throw Error('Impeller crossed grille, frame or rear support');
        });
        // Packed multi-material meshes may have only an autogenerated name.
        const surface = points.slice(start);
        const size = new THREE.Box2().setFromPoints(surface).getSize(new THREE.Vector2());
        const round = size.x > .002 && Math.abs(size.x - size.y) <= .0006;
        if (/^(Bearing_cap\d*|Hub\d*|Motor|10__Rotor_hub_\d|14__Rotor_2|\d+__Axial_fan_.*_[234])$/.test(mesh.name))
          hubs.set(mesh, enclosingCenter(surface));
        else if (round && !step) {
          const origin = node.getWorldPosition(new THREE.Vector3());
          const candidate = enclosingCenter(surface);
          if (candidate.distanceTo(new THREE.Vector2(origin[u], origin[v])) < .00025)
            hubs.set(mesh, candidate);
        } else if (initial.has(mesh)) hubs.set(mesh, enclosingCenter(surface));
      }
      const center = enclosingCenter(points);
      if (!step) centers.push(spin + ' ' + center.toArray().map(x => (1000*x).toFixed(4)).join(','));
      for (const [part, point] of [[node, center] as const, ...hubs]) {
        if (!step) initial.set(part, point);
        drift = Math.max(drift, point.distanceTo(initial.get(part)!));
        if (stem === 'NF-A12x25') expect(point.length()).toBeLessThan(.00005);
      }
    }
    animator.update(Math.PI / 12 / stepFanAngle(FAN_BASE_RPM.gpu, 1, 1, 1), true, mount);
  }
  console.log(stem, count, centers.join(' / '), 'drift mm', (drift*1000).toFixed(6), 'outside mm', (outside*1000).toFixed(6));
  expect(drift).toBeLessThan(.0001);
  expect(outside).toBeLessThanOrEqual(.0005);
  animator.rescan(hosts);
  expect(animator.handles.map(h => h.node.uuid)).toEqual(rotors.map(n => n.uuid));
}, 15_000);

it.each(['lp-p8','ncase-m2-round','formd-t1','dan-a4-h2o'] as const)('rescans mounted fans in %s', async id => {
  const { StudioEngine } = await import('../../src/engine/StudioEngine');
  const { mounted } = await mountBuild(id, { mobo: 'rog-b850i', gpu: 'rtx-5090-fe', psu: 'sf1000' });
  const animator = new FanAnimator();
  const engine = Object.assign(Object.create(StudioEngine.prototype), {
    mountedHardware: new Map([...mounted].map(([key,group]) => [key,{group}])),
    fanAnimator: animator, rgbController: new RgbController(),
    config: { systemPowerOn: true, rgbEnabled: false, rgbConfig: cloneRgbConfig() },
  });
  engine.refreshMotionAndLights();
  expect(animator.handles).toHaveLength(3);
  const initial = animator.handles.map(h => h.node.quaternion.clone());
  animator.update(.02, true, mount);
  engine.refreshMotionAndLights();
  expect(animator.handles).toHaveLength(3);
  animator.handles.forEach(({ node }, i) => expect(node.quaternion.angleTo(initial[i])).toBeGreaterThan(0));
});
