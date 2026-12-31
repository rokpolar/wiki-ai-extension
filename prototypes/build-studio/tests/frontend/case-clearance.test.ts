import * as T from 'three';
import { afterAll, beforeAll, expect, it } from 'vitest';
import { buildAioCoolantTubes } from '../../src/engine/assembly/aioBuilder';
import { getCatalogItem } from '../../src/engine/domain/hardwareCatalog';
import { buildProceduralPart } from '../../src/engine/assembly/proceduralHardware';
import { collectRotorNodes } from '../../src/engine/simulation/fanAnimator';
import { mountToSocket } from '../../src/engine/assembly/matingSystem';
import { discoverOrAttachPowerButton } from '../../src/engine/simulation/systemPowerAndRgb';
import { RgbController } from '../../src/engine/simulation/rgbController';
import { loadModel, mountBuild, overlapMm, worldBoxMm } from './datum-scene';
import { installDevParts, restoreCatalog } from './fixtures_dev_parts';

beforeAll(installDevParts);
afterAll(restoreCatalog);

const cases = ['lp-p8','ncase-m2-round','formd-t1','dan-a4-h2o'] as const;
const selection = { mobo:'rog-b850i', gpu:'rtx-5090-fe', psu:'sf1000', ram:'trident-z5-rgb' };
const v = (x=0,y=0,z=0) => new T.Vector3(x,y,z);

function meshes(root: T.Object3D) {
  const result: T.Mesh[] = [];
  root.traverse(n => { if (n instanceof T.Mesh) result.push(n); });
  return result;
}

// A box around the complete T1 assembly would fill the space above the
// shorter fan. Test each mesh against the mounted hardware and shell triangles.
function checkShell(panel: T.Mesh, parts: T.Box3[]) {
  const bounds = new T.Box3().setFromObject(panel,true);
  const candidates = parts.filter(box => box.intersectsBox(bounds));
  if (!candidates.length) return;
  const { index, attributes:{position} } = panel.geometry;
  const tri = new T.Triangle();
  const read = (point:T.Vector3,i:number) =>
    point.fromBufferAttribute(position,index ? index.getX(i) : i).applyMatrix4(panel.matrixWorld);
  for (let i=0; i<(index?.count ?? position.count); i+=3) {
    read(tri.a,i);
    read(tri.b,i+1);
    read(tri.c,i+2);
    if (candidates.some(box => box.intersectsTriangle(tri))) throw Error(panel.name+' intersects radiator');
  }
}

for (const cooler of ['cm-atmos-240','cm-atmos-240-white']) {
  it.each(cases)(cooler+' clears the assembled %s', async id => {
    const build = await mountBuild(id,{...selection,cooler});
    const {caseRoot,mounted} = build;
    expect(build.unmounted).toEqual([]);
    for (const key of ['socket_mobo_itx','socket_psu_sfx','socket_dimm_1','socket_dimm_2','socket_gpu_pcie']) {
      expect(mounted.has(key),key).toBe(true);
    }
    const rad = mounted.get('socket_rad_top')!;
    const pose = rad.matrixWorld.clone();
    const tubes = buildAioCoolantTubes({...build,mountedHardware:mounted});
    expect(tubes.children.filter(n => n.userData.route)).toHaveLength(2);
    caseRoot.updateMatrixWorld(true);
    expect(rad.matrixWorld.equals(pose)).toBe(true);
    const shell = meshes(caseRoot).filter(m => {
      for (let n:T.Object3D|null=m; n; n=n.parent) if (n===rad) return false;
      return true;
    });
    const targets = [...mounted].filter(([,part])=>part!==rad).map(([key,part])=>[key,worldBoxMm(part)] as const);
    const boxes = meshes(rad).map(m => {
      const box = worldBoxMm(m);
      for (const [key,target] of targets) expect(overlapMm(box,target),m.name+' / '+key).toBe(0);
      return box.applyMatrix4(new T.Matrix4().makeScale(.001,.001,.001)).expandByScalar(-.000005);
    });
    for (const panel of shell) checkShell(panel,boxes);
    const inside = worldBoxMm(await loadModel('/models/'+({
      'lp-p8':'LP-P8','ncase-m2-round':'M2-Round','formd-t1':'T1','dan-a4-h2o':'Dan-A4-H2O',
    })[id]+'.glb'));
    expect(inside.expandByScalar(-.01).containsBox(worldBoxMm(rad))).toBe(true);
    expect(collectRotorNodes(rad)).toHaveLength(2);
    if (id==='formd-t1') {
      expect(worldBoxMm(rad.getObjectByName('Slim_120x12')!).max.y).toBeCloseTo(47.3,2);
      expect(worldBoxMm(rad).max.y).toBeCloseTo(60.3,2);
    }
  });
}

// A ray from outside the mounting face must hit the first panel surface
// at the back of the part, within the quantization of the CAD export.
function contact(panels:T.Mesh[], point:T.Vector3, normal:T.Vector3) {
  const ray = new T.Raycaster(point.clone().addScaledVector(normal,.004),normal.clone().negate());
  const hit = ray.intersectObjects(panels,false)[0];
  expect(hit).toBeDefined();
  expect(Math.abs(hit.distance-.004)*1000,hit.object.name).toBeLessThan(.005);
}

it.each(cases)('%s seats the button and LED on structural surfaces', async id => {
  for (const cooler of [null,'cm-atmos-240','cm-atmos-240-white']) {
    const {caseRoot,mounted,caseBox} = await mountBuild(id,{...selection,cooler,fan_top:'nf-a12x15-slim'});
    const button = caseRoot.getObjectByName('case_power_button')!;
    const excluded = new Set([button,...mounted.values()].flatMap(meshes));
    const panels = meshes(caseRoot).filter(m=>!excluded.has(m));
    const bounds = new T.Box3().setFromObject(button,true);
    const base = bounds.getCenter(v());
    const axis = id==='formd-t1' || id==='dan-a4-h2o' ? 'x' : 'z';
    base[axis] = bounds.min[axis];
    const normalAxis = v().setComponent(axis==='x'?0:2,1);
    contact(panels,base,normalAxis);
    const radius = (bounds.max.y-bounds.min.y)*.48;
    const lateral = axis==='x'?'z':'x';
    const widthRadius = (bounds.max[lateral]-bounds.min[lateral])*.48;
    for (let i=0;i<12;i++) {
      const point = base.clone();
      point.y += radius*Math.sin((i+.5)*Math.PI/6);
      point[lateral] += widthRadius*Math.cos((i+.5)*Math.PI/6);
      contact(panels,point,normalAxis);
    }
    if (!cooler) expect(mounted.has('socket_fan_top_1')).toBe(true);
    const controller = new RgbController();
    controller.attachCaseAccents(caseRoot,caseBox);
    caseRoot.updateMatrixWorld(true);
    // No continuous exterior accent recess on these panels.
    expect(caseRoot.getObjectByName('case_exterior_led_bar')).toBeUndefined();
    const strip = caseRoot.getObjectByName('case_interior_led_strip')!;
    const normal = strip.getWorldDirection(v());
    for (const x of [-.0249,0,.0249]) for (const y of [-.0009,.0009]) {
      contact(panels,strip.localToWorld(v(x,y,0)),normal);
    }
    for (const [key,part] of mounted) expect(overlapMm(worldBoxMm(strip),worldBoxMm(part)),key).toBe(0);
    controller.detachAccents();
  }
});

it('LP-P8 seats the full 120 mm rear fan inside the window frame and above the FE',async()=>{
  const {caseRoot,byCategory} = await mountBuild('lp-p8',selection);
  const socket = caseRoot.getObjectByName('socket_fan_rear_1')!;
  const rear = buildProceduralPart('fan_rear',getCatalogItem('nf-a9x14-black')!,false);
  mountToSocket(socket,rear);
  for (const key of ['mobo','gpu']) expect(overlapMm(worldBoxMm(rear),worldBoxMm(byCategory.get(key)!))).toBe(0);
  rear.removeFromParent();
  // Stress the requested wall and GPU clearances with the oversized 120 mm envelope too.
  const fan = await loadModel('/models/NF-A12x25.glb');
  mountToSocket(socket,fan);
  const box = worldBoxMm(fan);
  expect(box.min.x).toBeGreaterThan(-81);
  expect(box.max.x).toBeLessThan(81);
  expect(box.min.y).toBeGreaterThan(78);
  expect(overlapMm(box,worldBoxMm(byCategory.get('gpu')!))).toBe(0);
});

it('ports align with the header mouths and the angled FE contact bank',async()=>{
  for (const [file,name,mesh,angle] of [
    ['B850-I','port_eps8','13__EPS_8_pin_3',0],
    ['B850-I','port_atx24','12__ATX_24_pin_3',0],
    ['RTX5090FE','port_12v2x6','19__12V-2x6_4',24],
  ] as const) {
    const root = await loadModel('/models/'+file+'.glb');
    root.updateMatrixWorld(true);
    const marker = root.getObjectByName(name)!;
    const part = root.getObjectByName(mesh) as T.Mesh;
    const q = new T.Quaternion().setFromAxisAngle(v(0,1,0),T.MathUtils.degToRad(angle));
    const normal = angle ? v(-1).applyQuaternion(q) : v(0,1);
    expect(marker.getWorldDirection(v()).angleTo(normal)).toBeLessThan(.00001);
    expect(v(1).transformDirection(marker.matrixWorld).angleTo(v(0,0,1).applyQuaternion(q))).toBeLessThan(.00001);
    const position = part.geometry.attributes.position;
    const face = new T.Box3();
    const toPort = marker.matrixWorld.clone().invert().multiply(part.matrixWorld);
    for (let i=0;i<position.count;i++) face.expandByPoint(v().fromBufferAttribute(position,i).applyMatrix4(toPort));
    expect(face.getSize(v()).x).toBeGreaterThan(face.getSize(v()).y);
    expect(face.getCenter(v()).setZ(face.max.z).length()*1000).toBeLessThan(.015);
  }
});

it('seats a community button on the slope and skips a rear-only opening',()=>{
  const root = new T.Group();
  const panel = new T.Mesh(new T.BoxGeometry(.16,.2,.004));
  panel.position.z = -.13;
  root.add(panel);
  const box = new T.Box3(v(-.08,-.1,-.14),v(.08,.1,.14));
  expect(discoverOrAttachPowerButton(root,box)).toBeNull();
  panel.position.z = .12;
  panel.rotation.y = .17;
  const button = discoverOrAttachPowerButton(root,box)!;
  button.updateWorldMatrix(true,true);
  const outward = v(0,1).transformDirection(button.matrixWorld);
  expect(outward.angleTo(panel.getWorldDirection(v()))).toBeLessThan(.00001);
  contact([panel],button.localToWorld(v(0,-.0011,0)),outward);
});
