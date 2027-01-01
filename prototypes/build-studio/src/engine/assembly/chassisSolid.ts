import * as THREE from 'three';
import { MeshBVH } from 'three-mesh-bvh';
import type { ChassisSwaps } from './riserCableBuilder';

/**
 * The chassis as exact triangles, for cables. Sheet metal is full of cutouts that bounding boxes (and coarse voxels)
 * close, so distances are measured to the real surfaces and a lead may use every opening it actually fits through.
 */

/** Slack kept between a finished strand and the sheet metal. */
const SKIN = .00005;
/** Spacing and reach of the cached distances. */
const CELL = .002;
const CACHED_REACH = .02;

export class ChassisSolid {
  private readonly target = { point: new THREE.Vector3(), distance: 0, faceIndex: 0 };
  private readonly probe = new THREE.Vector3();

  /** Exact distances at cell centres, filled in on demand. Routing asks for the same neighbourhoods over and over. */
  private readonly cells: Float32Array;
  private readonly dims: readonly [number, number, number];
  private readonly center = new THREE.Vector3();

  private constructor(private readonly bvh: MeshBVH, private readonly bounds: THREE.Box3) {
    const size = bounds.getSize(new THREE.Vector3());
    this.dims = [size.x, size.y, size.z].map(d => Math.ceil(d / CELL) + 1) as [number, number, number];
    this.cells = new Float32Array(this.dims[0] * this.dims[1] * this.dims[2]).fill(-1);
  }

  /** Triangles of `parts` that reach into `bounds`, in the space of `caseRoot`, with `swaps` applied. */
  static from(caseRoot: THREE.Object3D, bounds: THREE.Box3, parts: readonly THREE.Object3D[], swaps?: ChassisSwaps): ChassisSolid | null {
    caseRoot.updateWorldMatrix(true, true);
    const inverse = caseRoot.matrixWorld.clone().invert();
    const reach = bounds.clone().expandByScalar(.02);
    const meshes: { geometry: THREE.BufferGeometry; matrix: THREE.Matrix4 }[] = [];
    const box = new THREE.Box3();
    const visit = (node: THREE.Object3D) => {
      const swap = node instanceof THREE.Mesh ? swaps?.get(node) : undefined;
      if (node instanceof THREE.Mesh && swap !== null && node.geometry.getAttribute('position')) {
        const geometry = swap ?? node.geometry as THREE.BufferGeometry;
        const matrix = inverse.clone().multiply(node.matrixWorld);
        if (!geometry.boundingBox) geometry.computeBoundingBox();
        if (box.copy(geometry.boundingBox!).applyMatrix4(matrix).intersectsBox(reach)) meshes.push({ geometry, matrix });
      }
      node.children.forEach(visit);
    };
    parts.forEach(visit);

    // Rebuilding for a new cable style or density should not pay for the tree again.
    const key = [...reach.min.toArray(), ...reach.max.toArray(),
      ...meshes.flatMap(({ geometry, matrix }) => [geometry.uuid, ...matrix.elements.map(e => e.toFixed(6))])].join();
    const cached = cache.get(caseRoot);
    if (cached?.key === key) return cached.solid;

    const points: number[] = [];
    const corners = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
    for (const { geometry: { index, attributes: { position } }, matrix } of meshes) {
      const count = index?.count ?? position.count;
      for (let i = 0; i + 2 < count; i += 3) {
        corners.forEach((p, j) => p.fromBufferAttribute(position as THREE.BufferAttribute, index?.getX(i + j) ?? i + j).applyMatrix4(matrix));
        if (!box.setFromPoints(corners).intersectsBox(reach)) continue;
        for (const p of corners) points.push(p.x, p.y, p.z);
      }
    }
    let solid: ChassisSolid | null = null;
    if (points.length) {
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
      solid = new ChassisSolid(new MeshBVH(geometry), reach);
    }
    cache.set(caseRoot, { key, solid });
    return solid;
  }

  /** Closest real panel or rail, in case space. The BVH scratch target is reused. */
  nearest(point: THREE.Vector3, limit: number, result: THREE.Vector3): boolean {
    if (!this.bvh.closestPointToPoint(point, this.target, 0, limit)) return false;
    result.copy(this.target.point);
    return true;
  }

  /** Distance to the nearest surface, or `limit` when nothing is closer. */
  distance(point: THREE.Vector3, limit: number): number {
    return this.bvh.closestPointToPoint(point, this.target, 0, limit)?.distance ?? limit;
  }

  /**
   * A lower bound of the distance minus `wanted`, negative only when the point really is too close. Mostly answered
   * from the cached cell centres; the tree decides the close calls.
   */
  private slack(point: THREE.Vector3, wanted: number): number {
    const { min } = this.bounds;
    const [nx, ny, nz] = this.dims;
    const x = Math.floor((point.x - min.x) / CELL);
    const y = Math.floor((point.y - min.y) / CELL);
    const z = Math.floor((point.z - min.z) / CELL);
    if (x >= 0 && y >= 0 && z >= 0 && x < nx && y < ny && z < nz) {
      const at = (z * ny + y) * nx + x;
      this.center.set(min.x + (x + .5) * CELL, min.y + (y + .5) * CELL, min.z + (z + .5) * CELL);
      if (this.cells[at] < 0) this.cells[at] = this.distance(this.center, CACHED_REACH);
      const off = this.center.distanceTo(point);
      const low = this.cells[at] - off - wanted;
      if (low >= 0) return low;
      if (this.cells[at] < CACHED_REACH) {
        const high = this.cells[at] + off - wanted;
        if (high < 0) return high;
      }
    }
    return this.distance(point, wanted + .003) - wanted;
  }

  /** Whether the whole segment keeps `need(point)` away from every surface. `need` may change by at most 1 m/m. */
  segmentClear(a: THREE.Vector3, b: THREE.Vector3, need: (point: THREE.Vector3) => number): boolean {
    const length = a.distanceTo(b);
    for (let at = 0; ;) {
      this.probe.lerpVectors(a, b, length ? at / length : 0);
      const slack = this.slack(this.probe, need(this.probe));
      if (slack < 0) return false;
      if (at >= length) return true;
      // Both the distance and `need` are 1-Lipschitz: nothing can go wrong within half the slack.
      at = Math.min(length, at + Math.max(.0004, slack / 2));
    }
  }

  /** Exact check of finished cable meshes: tubes by centre line and radius, molded parts triangle by triangle. */
  clears(root: THREE.Object3D): boolean {
    root.updateMatrixWorld(true);
    let clear = true;
    root.traverse(node => {
      if (!clear || !(node instanceof THREE.Mesh)) return;
      clear = node.geometry instanceof THREE.TubeGeometry ? this.clearsTube(node) : !this.cuts(node.geometry, node.matrixWorld);
    });
    return clear;
  }

  private clearsTube(mesh: THREE.Mesh<THREE.TubeGeometry>): boolean {
    const { radius, radialSegments, tubularSegments } = mesh.geometry.parameters;
    const positions = mesh.geometry.getAttribute('position');
    const need = radius + SKIN;
    const vertex = new THREE.Vector3();
    let last: THREE.Vector3 | undefined;
    for (let ring = 0; ring <= tubularSegments; ring++) {
      const center = new THREE.Vector3();
      for (let i = 0; i < radialSegments; i++) center.add(vertex.fromBufferAttribute(positions, ring * (radialSegments + 1) + i));
      center.divideScalar(radialSegments).applyMatrix4(mesh.matrixWorld);
      if (!this.segmentClear(last ?? center, center, () => need)) return false;
      last = center;
    }
    return true;
  }

  private cuts(geometry: THREE.BufferGeometry, matrix: THREE.Matrix4): boolean {
    if (!geometry.boundingBox) geometry.computeBoundingBox();
    if (!this.bvh.intersectsBox(geometry.boundingBox!, matrix)) return false;
    // The tree reorders its index, so give it one of its own.
    const copy = new THREE.BufferGeometry();
    copy.setAttribute('position', geometry.getAttribute('position'));
    copy.setIndex(geometry.index ? geometry.index.clone() : null);
    (copy as THREE.BufferGeometry & { boundsTree?: MeshBVH }).boundsTree = new MeshBVH(copy);
    return this.bvh.intersectsGeometry(copy, matrix);
  }
}

const cache = new WeakMap<THREE.Object3D, { key: string; solid: ChassisSolid | null }>();
