// Headless approval uses the same GLB decoder, assembly loader and animation steps as the UI.
import { readFileSync, writeFileSync } from 'node:fs';
import { upgradeLegacyGroup } from '../../src/engine/domain/legacyCaseMotion';
import { Group, Box3 } from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { adoptCaseNodes } from '../../src/engine/assembly/caseLoader';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { poseCaseNodes, stepExplodeState } from '../../src/engine/simulation/explodeAnimator';
import { validCaseMotion } from '../../src/engine/domain/caseMotion.mjs';

globalThis.self = globalThis;
globalThis.createImageBitmap = async () => ({ width: 1, height: 1 });
globalThis.ProgressEvent ??= class {};
const assert = (ok, message) => { if (!ok) throw Error(message); };
const axes = { shell: [1,1], left: [0,-1], right: [0,1], front: [2,1], rear: [2,-1], top: [1,1], bottom: [1,-1] };

async function verify(id, bytes) {
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
  loader.manager.setURLModifier(url => {
    assert(/^(data:|blob:)/.test(url), 'External resources forbidden');
    return url;
  });
  const { scene } = await loader.parseAsync(Uint8Array.from(bytes).buffer, '');
  const seed = getCaseDefinition(id);
  const def = seed.id === id ? seed : { ...seed, id, sidePanelGroups: [], spine: undefined, sidePanelTravelM: .16 };
  const { nodes, caseDef } = adoptCaseNodes(scene, def, new Group());
  const parts = nodes.filter(n => n.object.userData.part != null);
  const shell = caseDef.liftOffShell;
  const bounds = new Box3();
  const sides = new Map();
  const roles = new Set();
  for (const n of parts) {
    const e = n.object.userData;
    assert(validCaseMotion(e), 'Invalid motion: ' + n.label);
    roles.add(e.panelRole);
    const size = new Box3().setFromObject(n.object);
    bounds.union(size);
    if (['shell','left','right'].includes(e.panelRole)) {
      if (!sides.has(e.panelRole)) sides.set(e.panelRole, new Box3());
      sides.get(e.panelRole).union(size);
    }
    assert(!size.isEmpty() && Number.isFinite(size.max.distanceTo(size.min)), 'Empty group: ' + n.label);
  }
  assert(shell || (roles.has('left') && roles.has('right')), 'Missing sides');
  const center = (bounds.min.x + bounds.max.x) / 2;
  if (shell) {
    const box = sides.get('shell');
    assert(box.min.x < center && box.max.x > center &&
      box.max.y - box.min.y > (bounds.max.y - bounds.min.y) / 2, 'Shell must wrap both sides');
  } else {
    const left = sides.get('left'), right = sides.get('right');
    assert(left.min.x + left.max.x < center * 2 && right.min.x + right.max.x > center * 2, 'Swapped sides');
  }
  let state = { sideOpen: 0, explode: 0, spineDeltaX: 0 };
  function animate(sideOpen, explode) {
    const target = { sideOpen, explode, spineDeltaX: 0 };
    for (let i = 0; i < 100; i++) {
      const step = stepExplodeState(state, target, 1 / 60, false);
      if (!step) return;
      state = step;
      poseCaseNodes(nodes, caseDef, state, null);
      for (const n of parts) {
        const role = n.object.userData.panelRole;
        const side = shell ? [4,5].includes(n.partGroup) : ['left','right'].includes(role);
        const delta = n.object.position.clone().sub(n.basePosition);
        const v = delta.toArray();
        assert(n.object.visible === (!side || state.sideOpen < .96), 'Visibility: ' + n.label);
        if (state.sideOpen > .0005 && side) {
          const [axis, sign] = axes[role];
          const moving = !shell || n.partGroup !== 4 || state.sideOpen > .24;
          assert((!moving || sign * v[axis] > 0) && v.every((x,i) => i === axis || Math.abs(x) < 1e-7),
            'Opening: ' + n.label);
        } else if (state.explode && axes[role]) {
          const [axis, sign] = axes[role];
          assert(sign * v[axis] > 0 && v.every((x,i) => i === axis || Math.abs(x) < 1e-7), 'Explosion: ' + n.label);
        } else if (!state.explode || role === 'fixed') {
          assert(delta.length() < 1e-7, 'Drift: ' + n.label);
        }
      }
    }
    throw Error('Animation timeout');
  }
  for (const target of [[1,0],[0,0],[0,1],[0,0]]) {
    animate(...target);
    if (!target.some(Boolean)) assert(parts.every(n => n.object.visible && n.object.position.equals(n.basePosition)), 'Return');
  }
  console.log('PASS', id, parts.length, ...roles);
}

// Migration is an offline build operation only. Never infer missing metadata for approval.
async function main() {
  const id = process.argv[2];
  const bytes = readFileSync(0);
  if (process.argv[3] !== '--normalize') return verify(id, bytes);
  const def = getCaseDefinition(id);
  assert(def.id === id, 'Unknown legacy case');
  const end = 20 + bytes.readUInt32LE(12);
  const doc = JSON.parse(bytes.subarray(20, end));
  const vectors = new Map();
  let serial = Math.max(...doc.nodes.map(n => n.extras?.part ?? 0));
  for (const i of doc.scenes[doc.scene ?? 0].nodes) {
    const n = doc.nodes[i];
    if (n.extras?.part == null) continue;
    const e = upgradeLegacyGroup(def, n.extras, n.name);
    // Legacy rails with distinct translations are independent internal pieces.
    const key = JSON.stringify([e.part, e.travel]);
    if (!vectors.has(key)) {
      vectors.set(key, [...vectors.values()].includes(e.part) ? ++serial : e.part);
    }
    n.extras = { ...e, part: vectors.get(key) };
  }
  const json = Buffer.from(JSON.stringify(doc));
  const chunk = Buffer.concat([json, Buffer.alloc((4 - json.length % 4) % 4, 32)]);
  const output = Buffer.concat([bytes.subarray(0,20), chunk, bytes.subarray(end)]);
  output.writeUInt32LE(output.length, 8);
  output.writeUInt32LE(chunk.length, 12);
  await verify(id, output);
  writeFileSync(process.argv[4], output);
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
