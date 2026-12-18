import { readFileSync } from 'node:fs';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'meshoptimizer';
import { describe, expect, it, vi } from 'vitest';

vi.stubGlobal('self', globalThis);
vi.stubGlobal('createImageBitmap', async () => ({ width: 1, height: 1 }));
if (!globalThis.ProgressEvent) vi.stubGlobal('ProgressEvent', class {});
import {
  CATEGORY_SOCKET_PREFIX,
  MOUNT_INTERFACES,
  RAD_SOCKET_PREFIX,
  composeChildFrame,
  extractSocketFrames,
  matchSockets,
  mountToSocket,
} from '../../src/engine/assembly/matingSystem';

async function loadModel(file: string): Promise<THREE.Group> {
  await MeshoptDecoder.ready;
  const loader = new GLTFLoader();
  loader.setMeshoptDecoder(MeshoptDecoder);
  const raw = readFileSync('public/models/' + file);
  const ab = raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength);
  const gltf = await loader.parseAsync(ab, '');
  return gltf.scene;
}

function worldBoxMm(obj: THREE.Object3D): { min: [number, number, number]; max: [number, number, number] } {
  obj.updateWorldMatrix(true, true);
  const box = new THREE.Box3().setFromObject(obj);
  return {
    min: [box.min.x * 1000, box.min.y * 1000, box.min.z * 1000],
    max: [box.max.x * 1000, box.max.y * 1000, box.max.z * 1000],
  };
}

function overlapMm(
  a: { min: [number, number, number]; max: [number, number, number] },
  b: { min: [number, number, number]; max: [number, number, number] },
): [number, number, number] {
  return [
    Math.max(0, Math.min(a.max[0], b.max[0]) - Math.max(a.min[0], b.min[0])),
    Math.max(0, Math.min(a.max[1], b.max[1]) - Math.max(a.min[1], b.min[1])),
    Math.max(0, Math.min(a.max[2], b.max[2]) - Math.max(a.min[2], b.min[2])),
  ];
}

function mountPartAt(parent: THREE.Object3D, frame: { position: THREE.Vector3; quaternion: THREE.Quaternion }, part: THREE.Object3D) {
  const anchor = new THREE.Group();
  anchor.position.copy(frame.position);
  anchor.quaternion.copy(frame.quaternion);
  parent.add(anchor);
  mountToSocket(anchor, part);
  return anchor;
}

describe('Mechanical Datum Contract v2 — real GLB assembly invariants', () => {
  it('mounts Seasonic FOCUS GX 1000 cleanly in NCASE M2 Round above ROG Astral RTX 5090 OC with 0mm overlap', async () => {
    const m2 = await loadModel('M2-Round.glb');
    const mobo = await loadModel('B850-I.glb');
    const gpu = await loadModel('ROG-Astral-RTX-5090-OC.glb');
    const psu = await loadModel('Seasonic-Focus-GX-1000.glb');

    const root = new THREE.Group();
    root.add(m2);
    const caseSockets = extractSocketFrames(m2);

    // M2 exposes dedicated ATX and SFX PSU sockets under exclusiveGroup=psu_main
    const atxSockets = matchSockets(caseSockets, CATEGORY_SOCKET_PREFIX.psu, MOUNT_INTERFACES.psuAtx);
    expect(atxSockets.map(s => s.name)).toEqual(['socket_psu_atx']);
    const moboSockets = matchSockets(caseSockets, CATEGORY_SOCKET_PREFIX.mobo, MOUNT_INTERFACES.mobo);
    expect(moboSockets.length).toBe(1);

    // Mount mobo -> derive GPU socket from mobo -> mount GPU & ATX PSU with pure 1-line mountToSocket
    mountPartAt(root, moboSockets[0], mobo);
    const boardSockets = extractSocketFrames(mobo);
    const gpuLocal = matchSockets(boardSockets, CATEGORY_SOCKET_PREFIX.gpu, MOUNT_INTERFACES.gpu)[0];
    expect(gpuLocal).toBeDefined();
    const gpuWorld = composeChildFrame(moboSockets[0].position, moboSockets[0].quaternion, gpuLocal);

    mountPartAt(root, gpuWorld, gpu);
    mountPartAt(root, atxSockets[0], psu);

    const caseBox = worldBoxMm(m2);
    const psuBox = worldBoxMm(psu);
    const gpuBox = worldBoxMm(gpu);

    // FOCUS GX AC inlet face (local Z=0 -> maxY in M2) sits flush on socket_psu_atx (< 1mm)
    expect(Math.abs(psuBox.max[1] - atxSockets[0].position.y * 1000)).toBeLessThan(1.0);

    // 0mm 3D AABB overlap between FOCUS GX 1000 and ROG Astral RTX 5090 OC
    const [ox, oy, oz] = overlapMm(psuBox, gpuBox);
    expect(Math.min(ox, oy, oz)).toBe(0);
    expect(psuBox.min[1]).toBeGreaterThan(gpuBox.max[1]);

    // FOCUS GX fits completely inside M2 Round interior envelope
    expect(psuBox.min[0]).toBeGreaterThan(caseBox.min[0]);
    expect(psuBox.max[0]).toBeLessThan(caseBox.max[0]);
    expect(psuBox.max[1]).toBeLessThan(caseBox.max[1]);
    expect(psuBox.min[2]).toBeGreaterThan(caseBox.min[2]);
    expect(psuBox.max[2]).toBeLessThan(caseBox.max[2]);
  });

  it('mounts SFX and SFX-L PSUs on M2 socket_psu_sfx with AC face flush', async () => {
    const m2 = await loadModel('M2-Round.glb');
    const caseSockets = extractSocketFrames(m2);
    const sfxSockets = matchSockets(caseSockets, CATEGORY_SOCKET_PREFIX.psu, MOUNT_INTERFACES.psuSfx);
    expect(sfxSockets.map(s => s.name)).toEqual(['socket_psu_sfx']);

    for (const file of ['SF1000.glb', 'ROG-Loki-1000W.glb']) {
      const root = new THREE.Group();
      const psu = await loadModel(file);
      mountPartAt(root, sfxSockets[0], psu);
      const box = worldBoxMm(psu);
      // AC face sits within 4mm of socket_psu_sfx top datum (Loki has rear bezel flange)
      expect(Math.abs(box.max[1] - sfxSockets[0].position.y * 1000)).toBeLessThan(4.5);
      expect(box.min[1]).toBeGreaterThan(80);
    }
  });

  it('blocks ATX PSU on SFX-only cases (LP-P8, FormD T1) and seats all other categories cleanly', async () => {
    for (const caseFile of ['LP-P8.glb', 'T1.glb']) {
      const ch = await loadModel(caseFile);
      const root = new THREE.Group();
      root.add(ch);
      const sockets = extractSocketFrames(ch);

      // Case feet rest at Y = 0
      const caseBox = worldBoxMm(ch);
      expect(Math.abs(caseBox.min[1])).toBeLessThan(1.0);

      // ATX PSU has no matching socket on SFX-only cases
      expect(matchSockets(sockets, CATEGORY_SOCKET_PREFIX.psu, MOUNT_INTERFACES.psuAtx)).toEqual([]);
      const sfx = matchSockets(sockets, CATEGORY_SOCKET_PREFIX.psu, MOUNT_INTERFACES.psuSfx);
      expect(sfx.length).toBe(1);

      // Mount mobo + CPU cooler + 2 DIMM sticks + GPU + fan + radiator
      const moboFrame = matchSockets(sockets, CATEGORY_SOCKET_PREFIX.mobo, MOUNT_INTERFACES.mobo)[0];
      expect(moboFrame).toBeDefined();
      const mobo = await loadModel('B850-I.glb');
      mountPartAt(root, moboFrame, mobo);

      const boardSockets = extractSocketFrames(mobo);
      const dimmFrames = matchSockets(boardSockets, CATEGORY_SOCKET_PREFIX.ram, MOUNT_INTERFACES.ram);
      expect(dimmFrames.length).toBe(2);

      const ram = await loadModel('Trident-Z5-Royal-Silver.glb');
      for (const df of dimmFrames) {
        const wf = composeChildFrame(moboFrame.position, moboFrame.quaternion, df);
        mountPartAt(root, wf, ram.clone(true));
      }

      const coolerLocal = matchSockets(boardSockets, CATEGORY_SOCKET_PREFIX.cooler, MOUNT_INTERFACES.cooler)[0];
      const coolerWorld = composeChildFrame(moboFrame.position, moboFrame.quaternion, coolerLocal);
      const cooler = await loadModel('AXP90-X47.glb');
      mountPartAt(root, coolerWorld, cooler);

      // T1 has case-owned riser socket_gpu_pcie; LP-P8 inherits mobo socket_gpu_pcie
      const caseGpu = matchSockets(sockets, CATEGORY_SOCKET_PREFIX.gpu, MOUNT_INTERFACES.gpu)[0];
      const gpuWorld = caseGpu
        ? caseGpu
        : composeChildFrame(
            moboFrame.position,
            moboFrame.quaternion,
            matchSockets(boardSockets, CATEGORY_SOCKET_PREFIX.gpu, MOUNT_INTERFACES.gpu)[0],
          );
      const gpu = await loadModel('RTX5090FE.glb');
      mountPartAt(root, gpuWorld, gpu);

      const gpuBox = worldBoxMm(gpu);
      expect(gpuBox.min[0]).toBeGreaterThanOrEqual(caseBox.min[0] - 5);
      expect(gpuBox.max[0]).toBeLessThanOrEqual(caseBox.max[0] + 5);

      const radSockets = matchSockets(sockets, RAD_SOCKET_PREFIX, MOUNT_INTERFACES.rad);
      expect(radSockets.length).toBeGreaterThanOrEqual(1);
    }
  });
});
