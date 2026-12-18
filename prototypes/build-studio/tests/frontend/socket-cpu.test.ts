import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { getCatalogItem } from '../../src/engine/domain/hardwareCatalog';
import { extractSocketFrames, mountToSocket } from '../../src/engine/assembly/matingSystem';
import {
  buildProceduralPart,
  buildSocketCpuMount,
  createSocketCpuMesh,
  deriveSocketCpuFrame,
  socketCpuHeightM,
} from '../../src/engine/assembly/proceduralHardware';
import { boardLocalExplodeDelta } from '../../src/engine/StudioEngine';

function boxOf(obj: THREE.Object3D): THREE.Box3 {
  obj.updateWorldMatrix(true, true);
  return new THREE.Box3().setFromObject(obj);
}

function overlap(a: THREE.Box3, b: THREE.Box3, axis: 'x' | 'y' | 'z'): number {
  return Math.min(a.max[axis], b.max[axis]) - Math.max(a.min[axis], b.min[axis]);
}

describe('socket-standard CPU', () => {
  it('builds an AM5 package on the bottom contact origin', () => {
    const cpu = createSocketCpuMesh('AM5');
    const box = boxOf(cpu);
    expect(cpu.getObjectByName('cpu_pcb')).toBeTruthy();
    expect(cpu.getObjectByName('cpu_ihs')).toBeTruthy();
    expect(cpu.getObjectByName('cpu_smd')?.children.length).toBeGreaterThan(3);
    expect(cpu.getObjectByName('cpu_align_mark')).toBeTruthy();
    expect(cpu.getObjectByName('cpu_etch')?.userData.label).toBe('AM5');
    expect(box.min.y).toBeCloseTo(0, 4);
    expect(box.max.y * 1000).toBeCloseTo(4.4, 1);
    expect((box.max.x - box.min.x) * 1000).toBeCloseTo(40, 1);
    expect((box.max.z - box.min.z) * 1000).toBeCloseTo(40, 1);
    expect(socketCpuHeightM('AM5')).toBeCloseTo(0.0044, 6);
  });

  it('builds rectangular LGA1700 and LGA1851 packages', () => {
    for (const socket of ['LGA1700', 'LGA1851'] as const) {
      const cpu = createSocketCpuMesh(socket);
      const box = boxOf(cpu);
      expect(cpu.getObjectByName('cpu_etch')?.userData.label).toBe(socket);
      expect(cpu.getObjectByName('cpu_ihs')?.children.length).toBe(2);
      expect((box.max.x - box.min.x) * 1000).toBeCloseTo(37.5, 1);
      expect((box.max.z - box.min.z) * 1000).toBeCloseTo(45, 1);
      expect(box.max.y * 1000).toBeCloseTo(4.2, 1);
      expect(box.min.y).toBeCloseTo(0, 4);
    }
  });

  it('seats under the cooler datum and lifts halfway when exploded', () => {
    const board = buildProceduralPart('mobo', getCatalogItem('rog-b850i')!, false, {});
    const coolerFrame = extractSocketFrames(board).get('socket_cooler_cpu');
    expect(coolerFrame).toBeTruthy();
    const built = buildSocketCpuMount(board, getCatalogItem('rog-b850i'), coolerFrame!);
    expect(built.socketType).toBe('AM5');
    expect(built.name).toBe('socket_cpu');
    expect(built.extraTravel[1]).toBeCloseTo((coolerFrame!.extraTravel[1] ?? 0) / 2, 6);

    const root = new THREE.Group();
    const coolerAnchor = new THREE.Group();
    const cpuAnchor = new THREE.Group();
    coolerAnchor.position.copy(coolerFrame!.position);
    coolerAnchor.quaternion.copy(coolerFrame!.quaternion);
    cpuAnchor.position.copy(built.position);
    cpuAnchor.quaternion.copy(built.quaternion);
    root.add(coolerAnchor, cpuAnchor);

    const cooler = buildProceduralPart('cooler', getCatalogItem('nh-l9a-am5')!, false, {});
    mountToSocket(coolerAnchor, cooler);
    mountToSocket(cpuAnchor, built.mesh);
    const cpuBox = boxOf(built.mesh);
    const coolerBox = boxOf(cooler);
    expect(overlap(cpuBox, coolerBox, 'x')).toBeGreaterThan(0.01);
    expect(overlap(cpuBox, coolerBox, 'z')).toBeGreaterThan(0.01);
    expect(overlap(cpuBox, coolerBox, 'y')).toBeLessThan(0.00015);

    const aio = buildProceduralPart('cooler', getCatalogItem('cm-atmos-240')!, false, {});
    const aioAnchor = new THREE.Group();
    aioAnchor.position.copy(coolerFrame!.position);
    aioAnchor.quaternion.copy(coolerFrame!.quaternion);
    root.add(aioAnchor);
    mountToSocket(aioAnchor, aio);
    expect(overlap(cpuBox, boxOf(aio), 'y')).toBeLessThan(0.00015);

    const parentQ = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), Math.PI / 2);
    const cpuLift = boardLocalExplodeDelta(parentQ, built.extraTravel, 1);
    const coolerLift = boardLocalExplodeDelta(parentQ, coolerFrame!.extraTravel, 1);
    expect(cpuLift.length()).toBeCloseTo(coolerLift.length() / 2, 5);
    expect(cpuLift.length()).toBeGreaterThan(0.02);

    const restY = built.position.y;
    cpuAnchor.position.copy(built.position).add(boardLocalExplodeDelta(new THREE.Quaternion(), built.extraTravel, 1));
    coolerAnchor.position.copy(coolerFrame!.position).add(
      boardLocalExplodeDelta(new THREE.Quaternion(), coolerFrame!.extraTravel, 1),
    );
    expect(cpuAnchor.position.y - restY).toBeCloseTo(0.03, 5);
    expect(cpuAnchor.position.y).toBeLessThan(coolerAnchor.position.y);
  });

  it('uses mate_am5 when the board embeds a package-bottom datum', () => {
    const board = new THREE.Group();
    board.position.set(1, 2, 3);
    board.quaternion.setFromAxisAngle(new THREE.Vector3(0, 1, 0), 0.4);
    const marker = new THREE.Object3D();
    marker.name = 'mate_am5';
    marker.position.set(0.02, 0.003, -0.01);
    board.add(marker);
    const cooler = {
      position: new THREE.Vector3(0.088, 0.00964, 0.072),
      quaternion: new THREE.Quaternion(0, 0.707106781, 0, 0.707106781),
      extraTravel: [0, 0.06, 0] as [number, number, number],
    };
    const derived = deriveSocketCpuFrame(cooler, socketCpuHeightM('LGA1700'));
    expect(derived.position.y).toBeCloseTo(cooler.position.y - socketCpuHeightM('LGA1700'), 5);
    const built = buildSocketCpuMount(board, { name: 'Z790', subtitle: 'LGA1700' }, cooler);
    expect(built.socketType).toBe('LGA1700');
    expect(built.position.x).toBeCloseTo(0.02, 5);
    expect(built.position.y).toBeCloseTo(0.003, 5);
    expect(built.position.z).toBeCloseTo(-0.01, 5);
    expect(built.mesh.userData.socketType).toBe('LGA1700');
  });
});
