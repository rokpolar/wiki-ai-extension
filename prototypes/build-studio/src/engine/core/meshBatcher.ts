import * as THREE from 'three';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import { isControllableRgbMaterial } from '../simulation/rgbController';
import { objectIsPowerButton } from '../simulation/systemPowerAndRgb';

type Leaf = THREE.Mesh<THREE.BufferGeometry, THREE.Material>;
interface BatchOptions {
  rigidHardware?: boolean;
  // Case parts retain their individual identity for picking and isolation.
  motionKey?: (part: THREE.Object3D) => string | undefined;
  onBatch?: (batch: Leaf, sources: Leaf[]) => void;
}

// Superset of collectRotorNodes, including Loki's motor and badge cluster.
// Do not run the animator's pivot-building pass on a pooled template.
const dynamic = /^F01_Dynamic_180|^F01_RidgeFans|^Ridge_AC_plug|^Ridge_slot_|rotor|blade|impeller|임펠러|fan_hub|^hub\d*$|^\d+__axial_fan_|^motor$|^rog_emblem|power.?button|전원.?키|glass|(?:^|_)(?:socket|port|mate)_|^socket\d*$|vrm.?heatsink|^pump$|rgb_strip|__288_contacts|modular.?p(?:anel|late)|p05.?type.?5|atx.?24|atx.?1[08]p|pcie.*8p|^d0[1-6]|^d1[01]|12v[2h]/i;

function bake(mesh: Leaf, transform: THREE.Matrix4, floor: number) {
  const src = mesh.geometry;
  const sign = Math.sign(transform.determinant());
  const g = new THREE.BufferGeometry();
  // Decode normalized Meshopt attributes before transforming into metres.
  for (const name of ['position', 'normal', 'uv', 'tangent']) {
    const attr = src.getAttribute(name);
    if (!attr && name !== 'uv') continue;
    const size = name === 'uv' ? 2 : name === 'tangent' ? 4 : 3;
    const out = new THREE.BufferAttribute(new Float32Array(src.attributes.position.count * size), size);
    if (attr) for (let i = 0; i < attr.count; i++) {
      out.setXY(i, attr.getX(i), attr.getY(i));
      if (size >= 3) out.setZ(i, attr.getZ(i));
      if (size === 4) out.setW(i, attr.getW(i) * sign);
    }
    g.setAttribute(name, out);
  }
  const count = src.index?.count ?? src.attributes.position.count;
  const index = new Uint32Array(count);
  for (let i = 0; i < count; i++) index[i] = src.index?.getX(i) ?? i;
  g.setIndex(new THREE.BufferAttribute(index, 1));
  if (!g.attributes.normal) g.computeVertexNormals();
  if (sign < 0) for (let i = 0; i < count; i += 3) {
    const first = index[i];
    index[i] = index[i+1];
    index[i+1] = first;
  }
  g.applyMatrix4(transform);

  // Approximate occlusion by the floor and inward-facing recesses of each part.
  g.computeBoundingBox();
  const center = g.boundingBox!.getCenter(new THREE.Vector3());
  const { position, normal } = g.attributes;
  const shade = new Uint8Array(position.count);
  const v = new THREE.Vector3(), n = new THREE.Vector3();
  for (let i = 0; i < position.count; i++) {
    v.fromBufferAttribute(position, i).sub(center).normalize();
    n.fromBufferAttribute(normal, i);
    const cavity = Math.max(0, -v.dot(n));
    const ground = THREE.MathUtils.clamp(1 - (position.getY(i) - floor) / .012, 0, 1);
    shade[i] = Math.round(255 * (.13 * cavity + .12 * ground * (1 - n.y) * .5));
  }
  g.setAttribute('bakedOcclusion', new THREE.BufferAttribute(shade, 1, true));
  return g;
}

function enableOcclusion(material: THREE.Material) {
  if (!(material instanceof THREE.MeshStandardMaterial) || material.userData.bakedOcclusion) return;
  material.userData.bakedOcclusion = true;
  const compilePerforation = material.userData.perforatedCoverage ? material.onBeforeCompile : undefined;
  // Missing scalar attributes default to zero on unbatched users of this material.
  material.onBeforeCompile = (shader, renderer) => {
    compilePerforation?.call(material, shader, renderer);
    shader.vertexShader = 'attribute float bakedOcclusion; varying float vOcclusion;\n' +
      shader.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvOcclusion = bakedOcclusion;');
    shader.fragmentShader = 'varying float vOcclusion;\n' +
      shader.fragmentShader.replace('#include <aomap_fragment>', '#include <aomap_fragment>\nreflectedLight.indirectDiffuse *= 1.0 - vOcclusion; reflectedLight.indirectSpecular *= 1.0 - vOcclusion;');
  };
  material.needsUpdate = true;
}

export function batchStaticMeshes(root: THREE.Object3D, options: BatchOptions = {}) {
  if (root.animations.length || root.userData.isRotorPivot || objectIsPowerButton(root)) return;
  root.updateWorldMatrix(true, true);
  if (!root.matrixWorld.determinant()) return;
  const inverse = root.matrixWorld.clone().invert();
  const groups = new Map<string, Leaf[]>();
  let floor = Infinity;
  function visit(node: THREE.Object3D, motion: string) {
    if (!node.visible || dynamic.test(node.name) || node.userData.isRotorPivot ||
        node.userData._isGlass || objectIsPowerButton(node) || node.animations.length ||
        node instanceof THREE.Bone || node instanceof THREE.SkinnedMesh) return;
    if (node.children.length) {
      // Leave case travel roots and every protected animation subtree mutable.
      if (options.rigidHardware && node instanceof THREE.Group && node.matrixAutoUpdate) {
        node.updateMatrix();
        node.matrixAutoUpdate = false;
      }
      node.children.forEach(child => visit(child, motion));
      return;
    }
    if (!(node instanceof THREE.Mesh) || node instanceof THREE.InstancedMesh || node.morphTargetInfluences) return;
    const mat = node.material;
    if (Array.isArray(mat) || mat.userData.singlePassPhysicalGlass ||
        (mat.onBeforeCompile !== THREE.Material.prototype.onBeforeCompile &&
          !mat.userData.bakedOcclusion && !mat.userData.perforatedCoverage) ||
        mat.transparent || mat.vertexColors || isControllableRgbMaterial(mat) ||
        /glass|SFF_LED_Fixed_Power/i.test(mat.name) || mat.userData.isPowerLed) return;
    const g: THREE.BufferGeometry = node.geometry;
    const position = g.attributes.position;
    if (!position || position.itemSize !== 3 || (g.index?.count ?? position.count) % 3 ||
        Object.values(g.attributes).some(a => a.count !== position.count) ||
        Object.keys(g.morphAttributes).length || g.drawRange.start || g.drawRange.count !== Infinity ||
        Object.keys(g.attributes).some(k => !['position','normal','uv','tangent'].includes(k)) ||
        !node.matrixWorld.determinant()) return;
    if (!g.boundingBox) g.computeBoundingBox();
    const box = g.boundingBox!.clone().applyMatrix4(node.matrixWorld);
    if (Math.max(...box.getSize(new THREE.Vector3()).toArray()) < .006) node.castShadow = false;
    floor = Math.min(floor, box.applyMatrix4(inverse).min.y);
    if (!options.motionKey || node.parent !== root) {
      if (node.matrixAutoUpdate) node.updateMatrix();
      node.matrixAutoUpdate = false;
    }
    const key = [motion, mat.uuid, !!g.attributes.tangent, node.castShadow, node.receiveShadow, node.renderOrder, node.layers.mask].join(':');
    const list = groups.get(key) ?? [];
    list.push(node);
    groups.set(key, list);
  }
  for (const child of root.children) {
    // Hardware part numbers are manufacturing labels. Only a mounted assembly moves.
    const motion = options.motionKey ? options.motionKey(child)
      : options.rigidHardware ? '' : String(child.userData.partGroup ?? child.userData.part ?? '');
    if (motion !== undefined) visit(child, motion);
  }
  for (const sources of groups.values()) {
    if (sources.length < 2) continue;
    const parts = sources.map(m => bake(m, inverse.clone().multiply(m.matrixWorld), floor));
    // Store per-source local AABBs as JSON-safe tuples so Object3D.clone() preserves exact cable/AIO obstacle gaps
    const sourceLocalBoxes: Array<[number, number, number, number, number, number]> = [];
    /** First corner and corner count of each source, parallel to `sourceLocalBoxes`. */
    const sourceRanges: Array<[number, number]> = [];
    let start = 0;
    for (const part of parts) {
      const count = part.index?.count ?? part.attributes.position.count;
      if (part.boundingBox && !part.boundingBox.isEmpty()) {
        const { min, max } = part.boundingBox;
        sourceLocalBoxes.push([min.x, min.y, min.z, max.x, max.y, max.z]);
        sourceRanges.push([start, count]);
      }
      start += count;
    }
    const geometry = mergeGeometries(parts, false);
    parts.forEach(g => g.dispose());
    if (!geometry) continue;
    const first = sources[0];
    enableOcclusion(first.material);
    const batch = new THREE.Mesh(geometry, first.material);
    batch.name = 'batch_' + first.material.name;
    batch.userData.sourceLocalBoxes = sourceLocalBoxes;
    batch.userData.sourceRanges = sourceRanges;
    batch.castShadow = first.castShadow;
    batch.receiveShadow = first.receiveShadow;
    batch.renderOrder = first.renderOrder;
    batch.layers.mask = first.layers.mask;
    batch.matrixAutoUpdate = !!options.motionKey;
    if (options.onBatch) options.onBatch(batch, sources);
    else {
      const removedGeos = new Set<THREE.BufferGeometry>();
      sources.forEach(m => {
        removedGeos.add(m.geometry);
        m.removeFromParent();
      });
      root.add(batch);
      const stillUsed = new Set<THREE.BufferGeometry>();
      root.traverse(o => { if (o instanceof THREE.Mesh) stillUsed.add(o.geometry); });
      for (const geo of removedGeos) {
        if (!stillUsed.has(geo)) geo.dispose();
      }
    }
  }
}
