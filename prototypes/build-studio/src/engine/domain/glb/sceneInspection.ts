import { validCaseMotion } from '../caseMotion.mjs';
import * as THREE from 'three';
import type { GLTF } from 'three/addons/loaders/GLTFLoader.js';
import { disposeThreeTree } from './dispose';
import { ASSET_COMPAT_RULES } from './rules';

export interface SceneInspection {
  triangles: number;
  meshes: number;
  hasNegativeScale: boolean;
  nonUnitScaleNodes: number;
  pureBlackMats: number;
  mirrorMats: number;
  doubleSideMats: number;
  extraLabelCount: number;
  motionWarnings: number;
  positions: Map<string, THREE.Vector3>;
  fanSockets: THREE.Object3D[];
  mateNode: THREE.Object3D | undefined;
  socketNodes: THREE.Object3D[];
  /** Socket nodes that were authored without any extras. */
  bareSockets: ReadonlySet<THREE.Object3D>;
  uniqueMats: Set<THREE.Material>;
  uniqueTex: Set<THREE.Texture>;
  bbox: THREE.Box3;
  dimsMm: [number, number, number];
  /** Size without the subtrees marked `extras.excludeFromBodyBounds`, which the wiki dimensions leave out too. */
  bodyDimsMm: [number, number, number];
  minMm: [number, number, number];
  maxMm: [number, number, number];
  maxTexturePx: number;
}

function getTextureSizePx(tex: THREE.Texture): number {
  const img = tex.image as { width?: number; height?: number } | undefined;
  if (!img) return 0;
  return Math.max(Number(img.width) || 0, Number(img.height) || 0);
}

/**
 * Walks the parsed scene once, collecting triangle/mesh counts, transform sanity,
 * material/texture stats, datum nodes, and the world bbox (mm). Disposes and throws
 * if no renderable mesh or a non-finite bbox is found.
 */
export function inspectScene(gltf: GLTF, sceneRoot: THREE.Group): SceneInspection {
  let triangles = 0;
  let meshes = 0;
  let hasNegativeScale = false;
  let nonUnitScaleNodes = 0;
  let pureBlackMats = 0;
  let mirrorMats = 0;
  let doubleSideMats = 0;
  let extraLabelCount = 0;
  let motionWarnings = 0;
  const groups = new Set<THREE.Object3D>();
  const covered = new Set<THREE.Object3D>();
  const vectors = new Map<number, string>();
  const panelRoles = new Map<number, string>();
  const positions = new Map<string, THREE.Vector3>();
  const fanSockets: THREE.Object3D[] = [];
  let mateNode: THREE.Object3D | undefined;
  const socketNodes: THREE.Object3D[] = [];
  const bareSockets = new Set<THREE.Object3D>();
  const uniqueMats = new Set<THREE.Material>();
  const uniqueTex = new Set<THREE.Texture>();
  const bbox = new THREE.Box3();
  const bodyBox = new THREE.Box3();
  const outsideBody = new Set<THREE.Object3D>();
  const tempBox = new THREE.Box3();

  sceneRoot.traverse((obj) => {
    // Use the authored node name, independent of Three's renaming and extras.name.
    const index = gltf.parser.associations.get(obj)?.nodes;
    const node = index === undefined ? undefined : gltf.parser.json.nodes[index];
    const name = node?.name;
    // Parents come first, so the mark reaches the whole subtree. Only node extras count, as on the server.
    if (node?.extras?.excludeFromBodyBounds === true || (obj.parent && outsideBody.has(obj.parent))) {
      outsideBody.add(obj);
    }
    if (typeof name === 'string' && /^(socket_|mate_|port_)/i.test(name)) {
      positions.set(name, new THREE.Vector3().setFromMatrixPosition(obj.matrixWorld));
      if (name.startsWith('socket_fan_') && node.extras !== undefined) fanSockets.push(obj);
      if (name === ASSET_COMPAT_RULES.datumNodes.mate) mateNode = obj;
      if (name.startsWith('socket_')) {
        socketNodes.push(obj);
        if (node.extras === undefined) bareSockets.add(obj);
      }
    }
    if (obj.userData.part != null || obj.userData.panelRole != null || obj.userData.travel != null) {
      const { part, panelRole } = obj.userData;
      groups.add(obj);
      const vector = JSON.stringify([obj.userData.travelSpace, obj.userData.travel]);
      if ((vectors.has(part) && vectors.get(part) !== vector) || !validCaseMotion(obj.userData) || (panelRoles.has(part) && panelRoles.get(part) !== panelRole)) {
        motionWarnings++;
      } else {
        panelRoles.set(part, panelRole);
        vectors.set(part, vector);
        if (panelRole !== 'internal' && panelRole !== 'fixed') extraLabelCount++;
      }
    }
    if (obj !== sceneRoot) {
      if (obj.scale.x < 0 || obj.scale.y < 0 || obj.scale.z < 0 || obj.matrixWorld.determinant() < 0) {
        hasNegativeScale = true;
      }
      if (
        Math.abs(Math.abs(obj.scale.x) - 1) > 1e-4 ||
        Math.abs(Math.abs(obj.scale.y) - 1) > 1e-4 ||
        Math.abs(Math.abs(obj.scale.z) - 1) > 1e-4
      ) {
        nonUnitScaleNodes++;
      }
    }

    const mesh = obj as THREE.Mesh;
    if (!mesh.isMesh || !mesh.geometry) return;
    let depth = 0;
    for (let ancestor: THREE.Object3D | null = obj; ancestor; ancestor = ancestor.parent) {
      if (groups.has(ancestor)) { covered.add(ancestor); depth++; }
    }
    if (depth !== 1) motionWarnings++;
    meshes++;

    const geo = mesh.geometry;
    let meshTris = 0;
    if (geo.index) {
      meshTris = Math.floor(geo.index.count / 3);
    } else if (geo.attributes.position) {
      meshTris = Math.floor(geo.attributes.position.count / 3);
    }

    const inst = obj as THREE.InstancedMesh;
    if (inst.isInstancedMesh) {
      triangles += meshTris * Math.max(1, inst.count);
      inst.computeBoundingBox();
      if (inst.boundingBox) {
        tempBox.copy(inst.boundingBox).applyMatrix4(inst.matrixWorld);
        bbox.union(tempBox);
        if (!outsideBody.has(obj)) bodyBox.union(tempBox);
      }
    } else {
      triangles += meshTris;
      bbox.expandByObject(mesh);
      if (!outsideBody.has(obj)) {
        // expandByObject() descends into child nodes, which may be marked themselves.
        if (!geo.boundingBox) geo.computeBoundingBox();
        bodyBox.union(tempBox.copy(geo.boundingBox!).applyMatrix4(mesh.matrixWorld));
      }
    }

    const matList = Array.isArray(mesh.material)
      ? mesh.material
      : mesh.material
        ? [mesh.material]
        : [];
    for (const mat of matList) {
      if (uniqueMats.has(mat)) continue;
      uniqueMats.add(mat);

      if (mat.side === THREE.DoubleSide) doubleSideMats++;
      const std = mat as THREE.MeshStandardMaterial;
      const isGlass =
        mat.name.startsWith('SFF_Glass') ||
        (std.transparent && (std.opacity ?? 1) < 0.5) ||
        ('transmission' in std && Number((std as THREE.MeshPhysicalMaterial).transmission) > 0.2);

      if (std.color && !isGlass) {
        const lum = std.color.r * 0.2126 + std.color.g * 0.7152 + std.color.b * 0.0722;
        if (lum < 0.003 && !std.map) pureBlackMats++;
      }
      if (typeof std.roughness === 'number' && std.roughness < 0.04 && !isGlass) {
        mirrorMats++;
      }

      const rec = mat as unknown as Record<string, unknown>;
      for (const val of Object.values(rec)) {
        if (val && typeof val === 'object' && (val as THREE.Texture).isTexture) {
          uniqueTex.add(val as THREE.Texture);
        }
      }
    }
  });

  if (meshes === 0 || bbox.isEmpty()) {
    disposeThreeTree(sceneRoot);
    throw new Error('GLB 내부에 렌더링 가능한 메시가 없습니다.');
  }

  const rawSizeMm = (box: THREE.Box3): [number, number, number] => {
    const { x, y, z } = box.getSize(new THREE.Vector3());
    return [x * 1000, y * 1000, z * 1000];
  };
  const round1 = (v: number) => Number(v.toFixed(1));
  const rawDimsMm = rawSizeMm(bbox);
  const dimsMm: [number, number, number] = [round1(rawDimsMm[0]), round1(rawDimsMm[1]), round1(rawDimsMm[2])];
  // Raw unrounded body dimensions match the backend's exact threshold comparison; with everything excluded, full size counts.
  const bodyDimsMm: [number, number, number] = bodyBox.isEmpty() ? rawDimsMm : rawSizeMm(bodyBox);
  const minMm: [number, number, number] = [
    Number((bbox.min.x * 1000).toFixed(1)),
    Number((bbox.min.y * 1000).toFixed(1)),
    Number((bbox.min.z * 1000).toFixed(1)),
  ];
  const maxMm: [number, number, number] = [
    Number((bbox.max.x * 1000).toFixed(1)),
    Number((bbox.max.y * 1000).toFixed(1)),
    Number((bbox.max.z * 1000).toFixed(1)),
  ];

  if (!dimsMm.every(Number.isFinite) || !minMm.every(Number.isFinite) || !maxMm.every(Number.isFinite)) {
    disposeThreeTree(sceneRoot);
    throw new Error('GLB 정점 좌표에 NaN 또는 Infinity가 포함되어 바운딩 박스를 계산할 수 없습니다.');
  }

  const roles = new Set(panelRoles.values());
  if (roles.has('shell')) {
    if (panelRoles.get(4) !== 'shell' || panelRoles.get(5) !== 'rear' || roles.has('left') || roles.has('right')) motionWarnings++;
  } else if (!roles.has('left') || !roles.has('right')) motionWarnings++;
  motionWarnings += groups.size - covered.size;
  let maxTexturePx = 0;
  for (const t of uniqueTex) {
    maxTexturePx = Math.max(maxTexturePx, getTextureSizePx(t));
  }

  return {
    triangles, meshes, hasNegativeScale, nonUnitScaleNodes, pureBlackMats, mirrorMats,
    doubleSideMats, extraLabelCount, motionWarnings, positions, fanSockets, mateNode, socketNodes, bareSockets,
    uniqueMats, uniqueTex, bbox, dimsMm, bodyDimsMm, minMm, maxMm, maxTexturePx,
  };
}
