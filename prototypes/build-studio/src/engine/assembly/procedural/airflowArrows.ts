import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import * as THREE from 'three';
import type { AirflowConfig, BuildSelection, CaseId } from '../../domain/types';
import { getCaseProfile } from '../../domain/caseProfiles';
import { getCatalogItem } from '../../domain/hardwareCatalog';
import { isAioCooler } from '../aioBuilder';

export function buildAirflowArrows(
  airflow: AirflowConfig,
  selection: BuildSelection,
  socketPositions: ReadonlyMap<string, THREE.Vector3>,
  caseId: CaseId = 'lp-p8'
): THREE.Group {
  const root = new THREE.Group();
  root.name = 'airflow_arrows';
  if (!airflow.showArrows) return root;

  const parts: THREE.BufferGeometry[] = [];
  const intake = new THREE.Color('#38bdf8');
  const exhaust = new THREE.Color('#f97316');
  const createArrow = (
    origin: THREE.Vector3,
    dir: THREE.Vector3,
    length: number,
    isIntake: boolean,
    subtle = false
  ) => {
    const color = isIntake ? intake : exhaust;
    const rotation = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize());
    const shaftLen = length * 0.62;
    const headLen = length * 0.38;
    const thick = subtle ? 0.7 : 1;
    const shaft = new THREE.CylinderGeometry(0.0032 * thick, 0.0032 * thick, shaftLen, 10);
    const head = new THREE.ConeGeometry(0.009 * thick, headLen, 14);
    shaft.translate(0, shaftLen / 2, 0);
    head.translate(0, shaftLen + headLen / 2, 0);
    for (const geo of [shaft, head]) {
      geo.applyQuaternion(rotation).translate(origin.x, origin.y, origin.z);
      const rgba = new THREE.BufferAttribute(new Float32Array(geo.attributes.position.count * 4), 4);
      for (let i = 0; i < rgba.count; i++) {
        rgba.setXYZW(i, color.r, color.g, color.b, subtle ? 0.55 : 0.92);
      }
      geo.setAttribute('color', rgba);
      parts.push(geo);
    }
  };

  const finish = () => {
    const geometry = mergeGeometries(parts, false);
    for (const part of parts) part.dispose();
    const material = new THREE.MeshBasicMaterial({
      vertexColors: true, transparent: true, toneMapped: false, fog: false,
    });
    const mesh = new THREE.Mesh(geometry, material);
    mesh.layers.set(1);
    root.add(mesh);
    return root;
  };

  const hasTopCooling =
    Boolean(selection.fan_top) || isAioCooler(getCatalogItem(selection.cooler));

  if (getCaseProfile(caseId).usesInvertedTopAirflowArrows) {
    const isIntake = airflow.top === 'intake';
    if (hasTopCooling) {
      const dir = new THREE.Vector3(0, isIntake ? 1 : -1, 0);
      for (const [name, pos] of socketPositions) {
        if (!name.startsWith('socket_fan_top_')) continue;
        const start = new THREE.Vector3(pos.x, pos.y + (isIntake ? -0.058 : -0.012), pos.z);
        createArrow(start, dir, 0.055, isIntake);
      }
    }
    // Side mesh panels (P03 -X / P04 +X): flow opposite to the bottom fans
    const sideIntake = !isIntake;
    for (const sx of [-1, 1]) {
      for (const z of [-0.07, 0.04]) {
        const outward = new THREE.Vector3(sx, 0, 0);
        const dir = sideIntake ? outward.clone().negate() : outward;
        const startX = sideIntake ? sx * 0.1 : sx * 0.066;
        createArrow(new THREE.Vector3(startX, 0.13, z), dir, 0.04, sideIntake, true);
      }
    }
    return finish();
  }

  // Bottom GPU intake (natural upward flow into LP-P8 bottom vents)
  for (const zOff of [-0.07, 0.0, 0.07]) {
    createArrow(new THREE.Vector3(0, -0.02, zOff), new THREE.Vector3(0, 1, 0), 0.055, true);
  }

  // Top fan / AIO radiator arrows
  if (hasTopCooling) {
    const pos = socketPositions.get('socket_fan_top_1');
    if (pos) {
      const isIntake = airflow.top === 'intake';
      const dir = new THREE.Vector3(0, isIntake ? -1 : 1, 0);
      for (const xOff of [-0.032, 0.032]) {
        const start = pos
          .clone()
          .add(new THREE.Vector3(xOff, isIntake ? 0.05 : -0.02, 0));
        createArrow(start, dir, 0.062, isIntake);
      }
    }
  }

  // Rear fan arrows
  if (selection.fan_rear) {
    const rearIds =
      selection.fan_rear === 'dual-nf-a9x25'
        ? ['socket_fan_rear_1', 'socket_fan_rear_2']
        : ['socket_fan_rear_1'];
    const isIntake = airflow.rear === 'intake';
    const dir = new THREE.Vector3(0, 0, isIntake ? 1 : -1);
    for (const id of rearIds) {
      const pos = socketPositions.get(id);
      if (!pos) continue;
      const start = pos.clone().add(new THREE.Vector3(0, 0, isIntake ? -0.055 : 0.015));
      createArrow(start, dir, 0.062, isIntake);
    }
  }

  return finish();
}
