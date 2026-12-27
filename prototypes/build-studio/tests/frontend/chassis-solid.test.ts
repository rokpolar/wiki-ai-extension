import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { ChassisSolid } from '../../src/engine/assembly/chassisSolid';

const BOUNDS = new THREE.Box3(new THREE.Vector3(-.1, -.1, -.1), new THREE.Vector3(.1, .1, .1));

/** A 160 mm sheet at z = 0, solid or with a 20 mm square cutout in the middle. */
function sheet(cutout: boolean) {
  const shape = new THREE.Shape([[-.08, -.08], [.08, -.08], [.08, .08], [-.08, .08]].map(([x, y]) => new THREE.Vector2(x, y)));
  if (cutout) shape.holes.push(new THREE.Path([[-.01, -.01], [-.01, .01], [.01, .01], [.01, -.01]].map(([x, y]) => new THREE.Vector2(x, y))));
  const caseRoot = new THREE.Group();
  const mesh = new THREE.Mesh(new THREE.ShapeGeometry(shape));
  caseRoot.add(mesh);
  return { caseRoot, mesh, solid: ChassisSolid.from(caseRoot, BOUNDS, [mesh])! };
}

function strand(radius: number, x = 0) {
  const path = new THREE.LineCurve3(new THREE.Vector3(x, 0, -.05), new THREE.Vector3(x, 0, .05));
  return new THREE.Mesh(new THREE.TubeGeometry(path, 12, radius, 8));
}
const through = (solid: ChassisSolid, need: number) =>
  solid.segmentClear(new THREE.Vector3(0, 0, -.05), new THREE.Vector3(0, 0, .05), () => need);

describe('ChassisSolid', () => {
  it('blocks a solid sheet', () => {
    const { solid } = sheet(false);
    expect(through(solid, .001)).toBe(false);
    expect(solid.clears(strand(.001))).toBe(false);
  });

  it('lets a cable through a cutout it fits, and only there', () => {
    const { solid } = sheet(true);
    expect(through(solid, .009)).toBe(true);
    expect(through(solid, .011)).toBe(false);
    expect(solid.clears(strand(.009))).toBe(true);
    expect(solid.clears(strand(.009, .005))).toBe(false);
  });

  it('checks molded housings triangle by triangle', () => {
    const { solid } = sheet(true);
    const housing = new THREE.Mesh(new THREE.BoxGeometry(.018, .018, .02));
    expect(solid.clears(housing)).toBe(true);
    housing.position.x = .004;
    expect(solid.clears(housing)).toBe(false);
  });

  it('ignores swapped-out meshes and uses the stand-in of trimmed ones', () => {
    const { caseRoot, mesh } = sheet(false);
    const open = sheet(true).mesh.geometry;
    expect(ChassisSolid.from(caseRoot, BOUNDS, [mesh], new Map([[mesh, null]]))).toBeNull();
    expect(through(ChassisSolid.from(caseRoot, BOUNDS, [mesh], new Map([[mesh, open]]))!, .009)).toBe(true);
    expect(through(ChassisSolid.from(caseRoot, BOUNDS, [mesh])!, .009)).toBe(false);
  });
});
