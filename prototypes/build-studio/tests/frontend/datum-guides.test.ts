import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import {
  MINI_ITX_HOLES_MM,
  buildDatumGuide,
  disposeDatumGuide,
} from '../../src/engine/domain/datumGuides';

function mesh(root: THREE.Object3D, name: string): THREE.Mesh {
  const found = root.getObjectByName(name);
  if (!(found instanceof THREE.Mesh)) throw new Error(`missing mesh ${name}`);
  return found;
}

describe('v2 datum guides', () => {
  it('draws a Y=0 plane, 10/50mm grid, and an RGB axis gizmo', () => {
    const guide = buildDatumGuide('cooler');
    const plane = mesh(guide, 'datum_plane');
    expect(plane.userData.matingAxis).toBe('y');
    const material = plane.material as THREE.MeshBasicMaterial;
    expect(material.transparent).toBe(true);
    expect(material.opacity).toBeLessThan(0.4);
    const grid = guide.getObjectByName('datum_grid');
    expect(grid?.userData.minorMm).toBe(10);
    expect(grid?.userData.majorMm).toBe(50);
    expect(guide.getObjectByName('axis_x')).toBeTruthy();
    expect(guide.getObjectByName('axis_y')).toBeTruthy();
    expect(guide.getObjectByName('axis_z')).toBeTruthy();
    expect(guide.getObjectByName('axis_nx')).toBeTruthy();
    expect(guide.getObjectByName('am5_ihs')).toBeTruthy();
    expect(guide.getObjectByName('am5_retention')).toBeTruthy();
    expect(guide.getObjectByName('growth_arrow')).toBeTruthy();
    disposeDatumGuide(guide);
    disposeDatumGuide(guide);
  });

  it('outlines a radiator lengthwise along Z instead of the CPU footprint', () => {
    const guide = buildDatumGuide('aio_rad');
    const size = new THREE.Box3().setFromObject(guide.getObjectByName('rad_240_outline')!).getSize(new THREE.Vector3());
    expect(size.x).toBeCloseTo(0.12);
    expect(size.z).toBeCloseTo(0.277);
    expect(guide.getObjectByName('am5_ihs')).toBeUndefined();
    disposeDatumGuide(guide);
  });

  it('places Mini-ITX standoffs on the B850-I datum corner', () => {
    const guide = buildDatumGuide('mobo');
    const holes: THREE.Vector3[] = [];
    guide.traverse((obj) => {
      if (obj.name === 'itx_hole') holes.push(obj.position);
    });
    expect(holes).toHaveLength(4);
    for (const [x, z] of MINI_ITX_HOLES_MM) {
      expect(holes.some((h) => Math.abs(h.x * 1000 - x) < 0.01 && Math.abs(h.z * 1000 - z) < 0.01)).toBe(true);
    }
    expect(guide.getObjectByName('itx_outline')).toBeTruthy();
    disposeDatumGuide(guide);
  });

  it('shows both PSU brackets on the Z=0 plane and fan screw squares', () => {
    const psu = buildDatumGuide('psu');
    expect(mesh(psu, 'datum_plane').userData.matingAxis).toBe('z');
    expect(psu.getObjectByName('psu_sfx_outline')?.visible).toBe(true);
    expect(psu.getObjectByName('psu_atx_outline')?.visible).toBe(true);
    const sfxOnly = buildDatumGuide('psu', { psuForm: 'sfx' });
    expect(sfxOnly.getObjectByName('psu_sfx_outline')?.visible).toBe(true);
    expect(sfxOnly.getObjectByName('psu_atx_outline')?.visible).toBe(false);
    disposeDatumGuide(psu);
    disposeDatumGuide(sfxOnly);

    const fan = buildDatumGuide('fan_top');
    const screws: THREE.Vector3[] = [];
    fan.traverse((obj) => {
      if (obj.name === 'fan_120_screw') screws.push(obj.position);
    });
    expect(screws).toHaveLength(4);
    expect(screws.some((p) => Math.abs(p.x * 1000 - 52.5) < 0.05 && Math.abs(p.z * 1000 - 52.5) < 0.05)).toBe(true);
    const screws140: THREE.Vector3[] = [];
    fan.traverse((obj) => {
      if (obj.name === 'fan_140_screw') screws140.push(obj.position);
    });
    expect(screws140.some((p) => Math.abs(Math.abs(p.x) * 1000 - 62.25) < 0.05)).toBe(true);
    expect(fan.getObjectByName('airflow_arrow')).toBeTruthy();
    disposeDatumGuide(fan);
  });

  it('marks gpu, ram, and case directions', () => {
    const gpu = buildDatumGuide('gpu');
    expect(mesh(gpu, 'datum_plane').userData.matingAxis).toBe('z');
    const finger = gpu.getObjectByName('pcie_goldfinger') as THREE.Line;
    finger.geometry.computeBoundingBox();
    expect((finger.geometry.boundingBox?.max.z ?? 0) * 1000).toBeCloseTo(89, 1);
    expect(gpu.getObjectByName('io_bracket_plane')).toBeTruthy();
    expect(gpu.getObjectByName('length_arrow')).toBeTruthy();
    disposeDatumGuide(gpu);

    const ram = buildDatumGuide('ram');
    const baseline = ram.getObjectByName('ddr5_baseline') as THREE.Line;
    baseline.geometry.computeBoundingBox();
    const span = (baseline.geometry.boundingBox?.max.x ?? 0) - (baseline.geometry.boundingBox?.min.x ?? 0);
    expect(span * 1000).toBeCloseTo(133.35, 2);
    expect(ram.getObjectByName('height_arrow')).toBeTruthy();
    disposeDatumGuide(ram);

    const shell = buildDatumGuide('case');
    expect(shell.getObjectByName('dir_front')).toBeTruthy();
    expect(shell.getObjectByName('dir_window')).toBeTruthy();
    expect(shell.getObjectByName('dir_rear')).toBeTruthy();
    disposeDatumGuide(shell);
  });
});
