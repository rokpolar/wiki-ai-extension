import * as T from 'three';
import { expect, it } from 'vitest';
import { mountToSocket } from '../../src/engine/assembly/matingSystem';
import { loadModel } from './datum-scene';

function mm(node: T.Object3D) {
  const box = new T.Box3().setFromObject(node, true);
  return new T.Box3(box.min.multiplyScalar(1000), box.max.multiplyScalar(1000));
}

// MSI batches its connector cavities with the shroud. Only the four openings reach
// the bracket face in the cavity mesh (see build-msi-inspire.mjs).
function msiPorts(card: T.Group) {
  const mesh = card.getObjectByName('Plastic_Matte_Cavity') as T.Mesh;
  const attr = mesh.geometry.attributes.position;
  const box = new T.Box3();
  const point = new T.Vector3();
  const inverse = card.matrixWorld.clone().invert();
  for (let i = 0; i < attr.count; i++) {
    point.fromBufferAttribute(attr, i).applyMatrix4(mesh.matrixWorld);
    if (point.clone().applyMatrix4(inverse).z < -.0872) box.expandByPoint(point.multiplyScalar(1000));
  }
  expect(box.isEmpty()).toBe(false);
  return box;
}

// Test the complete rectangular plug path against panel triangles, including
// bevels, bars, slot covers and screws. A panel AABB would fill every hole.
function openPath(panels: T.Mesh[], face: T.Box3, inner: number) {
  const path = face.clone();
  path.min.z = -250;
  path.max.z = inner;
  const tri = new T.Triangle();
  for (const mesh of panels) {
    const { index, attributes: { position } } = mesh.geometry;
    const read = (v: T.Vector3, i: number) => v.fromBufferAttribute(position, index ? index.getX(i) : i)
      .applyMatrix4(mesh.matrixWorld).multiplyScalar(1000);
    for (let i = 0; i < (index?.count ?? position.count); i += 3) {
      read(tri.a, i);
      read(tri.b, i + 1);
      read(tri.c, i + 2);
      if (path.intersectsTriangle(tri)) throw new Error(mesh.name + ' clips ' + JSON.stringify(path) + ' at ' + JSON.stringify(tri));
    }
  }
}

// Check the contact face of each post, including Dan's batched gold mesh.
function checkStandoffs(chassis: T.Group, board: T.Group) {
  const contacts: T.Vector3[] = [];
  const toBoard = board.matrixWorld.clone().invert();
  chassis.traverse(n => {
    if (!(n instanceof T.Mesh) || !/스탠드오프|C05_ITX_Tray|S07_Internal_spine.*gold/.test(n.name + n.parent?.name)) return;
    const matrix = toBoard.clone().multiply(n.matrixWorld);
    const attr = n.geometry.attributes.position;
    for (let i = 0; i < attr.count; i++) {
      const point = new T.Vector3().fromBufferAttribute(attr, i).applyMatrix4(matrix).multiplyScalar(1000);
      if (Math.abs(point.y) < .02) contacts.push(point);
    }
  });
  for (const [x, z] of [[33, 6.35], [10.2, 163.8], [165, 6.35], [165, 163.8]]) {
    const pad = new T.Vector3(x, 0, z);
    const face = new T.Box3().setFromPoints(contacts.filter(p => p.distanceTo(pad) < 3.5));
    expect(face.isEmpty()).toBe(false);
    expect(face.getCenter(new T.Vector3()).distanceTo(pad)).toBeLessThan(.05);
  }
}

it.each([
  ['lp-p8', 'LP-P8', /^(P07|R01|H2[1-6])/, -157, -163, 81, 11, 263, 157],
  ['ncase-m2-round', 'M2-Round', /^P07/, -180, -186, 79, 7, 259, 176],
  ['formd-t1', 'T1', /^R0/, -161.7, -163.5, 65, 14, 218, 155],
  ['dan-a4-h2o', 'Dan-A4-H2O', /^S06/, -161, -162, 68, 6, 240, 161],
] as const)('%s clears the ITX shield and both GPU connector rows', async (_, stem, rear, inner, flush, side, floor, lid, front) => {
  const chassis = await loadModel('/models/' + stem + '.glb');
  const caseBounds = mm(chassis);
  const panels: T.Mesh[] = [];
  chassis.traverse(n => {
    if (n instanceof T.Mesh && (rear.test(n.name) || rear.test(n.parent!.name))) panels.push(n);
  });
  expect(panels.length).toBeGreaterThan(0);
  const riser = chassis.getObjectByName('socket_gpu_pcie');
  const board = await loadModel('/models/B850-I.glb');
  mountToSocket(chassis.getObjectByName('socket_mobo_itx')!, board);
  chassis.updateMatrixWorld(true);
  checkStandoffs(chassis, board);
  const shield = mm(board.getObjectByName('24__Integrated_rear_IO_2')!);
  expect(mm(board.getObjectByName('24__Integrated_rear_IO_8')!).min.z).toBeCloseTo(flush, 1);
  openPath(panels, shield, inner);
  if (stem === 'LP-P8') {
    const tower = await loadModel('/models/PA120.glb');
    mountToSocket(board.getObjectByName('socket_cooler_cpu')!, tower);
    chassis.updateMatrixWorld(true);
    expect(mm(tower).min.x).toBeCloseTo(-73, 1);
  }
  for (const file of ['RTX5090FE', 'MSI-RTX-5080-INSPIRE-3X-OC']) {
    const card = await loadModel('/models/' + file + '.glb');
    mountToSocket(riser ?? board.getObjectByName('socket_gpu_pcie')!, card);
    chassis.updateMatrixWorld(true);
    const box = mm(card);
    expect(box.min.x).toBeGreaterThan(-side);
    expect(box.max.x).toBeLessThan(side);
    expect(box.min.y).toBeGreaterThan(floor);
    expect(box.max.y).toBeLessThan(lid);
    expect(box.min.z).toBeGreaterThan(caseBounds.min.z);
    expect(box.max.z).toBeLessThan(front);
    expect(Math.abs(box.min.z - inner)).toBeLessThan(2.5);
    const ports = file.startsWith('RTX') ? mm(card.getObjectByName('24__Display_IO_1')!) : msiPorts(card);
    expect(ports.getSize(new T.Vector3()).length()).toBeGreaterThan(70);
    openPath(panels, ports, inner);
    card.removeFromParent();
  }
});
