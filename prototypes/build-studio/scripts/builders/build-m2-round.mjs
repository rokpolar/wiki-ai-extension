// Classic Mini-ITX layout. Dimensions in mm, +Z front, Y up.
// https://ncased.com/products/m2-round — internal details estimated from photos.
//
// Mechanical Datum Contract v2: the exported GLB is post-processed by normalizeGlbBuffer() so it carries a
// `mate_primary` (case.chassis.v1, minY = 0) and 6-DoF `socket_*` Empties. The top-front PSU bracket is a flat
// plate + two lips: SFX (125mm) and ATX (150mm) PSUs hang from its underside (Y = 244mm) and never touch a wall.
import * as T from 'three';
import { readFileSync } from 'node:fs';
import { MOUNT_INTERFACES as IF, normalizeGlbBuffer } from '../lib/datum-lib.mjs';
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { writeFile } from 'node:fs/promises';
import { itxPosts } from '../lib/rear-panel.mjs';
import assert from 'node:assert/strict';

const scene = new T.Scene();
function finish(name, color) {
  const material = new T.MeshStandardMaterial({ color, metalness: 0.72, roughness: 0.36 });
  material.name = name;
  return material;
}
const shell = finish('SFF_Case_Primary', 0xd3d8e0);
const mesh = finish('SFF_Perf_Mesh', 0xabb1ba);
const rail = finish('Satin graphite', 0x474952);
const black = finish('SFF_Case_Fixed_Black', 0x121316);
const nickel = finish('SFF_Case_Fixed_Nickel', 0x787980);
function part(name, part) {
  const group = new T.Group();
  group.name = name;
  group.userData.part = part;
  group.scale.setScalar(0.001);
  scene.add(group);
  return group;
}
function add(parent, material, geometry, x, y, z) {
  // Project the studio's 8x8 perforation tile onto the panel at 2.5 mm pitch.
  const { position, normal, uv } = geometry.attributes;
  const tile = material === mesh ? 20 : 140;
  for (let i = 0; i < position.count; i++) {
    const u = Math.abs(normal.getX(i)) > 0.5 ? position.getZ(i) : position.getX(i);
    const v = Math.abs(normal.getY(i)) > 0.5 ? position.getZ(i) : position.getY(i);
    uv.setXY(i, u / tile, v / tile);
  }
  const item = new T.Mesh(geometry, material);
  item.position.set(x,y,z);
  parent.add(item);
  return item;
}
function box(parent, material, x,y,z, w,h,d, radius = 0) {
  return add(parent, material, radius ? new RoundedBoxGeometry(w,h,d,2,radius)
    : new T.BoxGeometry(w,h,d), x,y,z);
}
function disk(parent, material, x,y,z,r,h) {
  return add(parent, material, new T.CylinderGeometry(r,r,h,40), x,y,z);
}

const front = part('P01_Round_Front',1);
// Quarter-circle returns along the two vertical edges.
const profile = new T.Shape();
profile.moveTo(-83,174);
profile.lineTo(83,174);
profile.absarc(74,174,9,0,Math.PI/2);
profile.lineTo(-74,183);
profile.absarc(-74,174,9,Math.PI/2,Math.PI);
const face = new T.ExtrudeGeometry(profile,{depth:258,bevelEnabled:false});
face.rotateX(Math.PI/2);
add(front,shell,face,0,262,0);
disk(front,black,0,16,183,6.4,0.5).rotation.x = Math.PI/2;
const strip = new T.Object3D();
strip.name = 'rgb_strip_interior';
strip.position.set(0,55,174);
strip.rotation.y = Math.PI;
front.add(strip);
const button = disk(front,rail,0,16,183.45,5.6,0.4);
button.name = 'case_power_button';
button.rotation.x = Math.PI/2;
for (const sign of [-1,1]) {
  box(front,black,sign*32,16,183,5.8,14,0.6,0.3);
  box(front,nickel,sign*33,16,183.4,1.1,11,0.3);
}
box(front,black,-17,16,183,3.6,9.5,0.6,0.3);
box(front,nickel,-17,16,183.4,0.7,6,0.3);
box(front,black,17,16,183,2.2,8,0.5);
for (const sign of [-1,1]) {
  const side = part(sign < 0 ? 'P04_Left' : 'P05_Right',sign < 0 ? 4 : 5);
  const x = sign*82.25;
  box(side,mesh,x,133,-3,1.5,240,340);
  if (sign < 0) for (const y of [107.5,212.5]) box(side,rail,-79.75,y,0,3.5,8,348);
  for (const end of [-1,1]) {
    box(side,shell,x,133+end*123,-3,1.5,6,354);
    box(side,shell,x,133,-3+end*173.5,1.5,240,7);
  }
  const panel = part(sign > 0 ? 'S04_Top' : 'P03_Base',sign > 0 ? 2 : 3);
  const y = 133+sign*127.5;
  box(panel,mesh,0,y,-3,148,3,336);
  for (const end of [-1,1]) {
    box(panel,shell,end*78.5,y,-3,9,3,354);
    box(panel,shell,0,y,-3+end*172.5,148,3,9);
    for (const z of [-155,149]) {
      if (sign < 0) disk(panel,black,end*68,2,z,9,4);
    }
  }
}

const rear = part('P07_Rear',6);
for (const sign of [-1,1]) {
  box(rear,shell,sign*79,133,-181.5,8,258,3);
  box(rear,shell,0,133+sign*125,-181.5,150,8,3);
  for (const y of [14,252]) disk(rear,black,sign*79,y,-185.75,3,5.5).rotation.x = Math.PI/2;
}
box(rear,mesh,-24,154,-181.5,102,160,3);
box(rear,shell,0,246,-181.5,150,24,3);
box(rear,black,-48,245,-183,30,19,2,1);
for (const x of [-55,-48,-41]) box(rear,nickel,x,245,-184,2,6,1);
box(rear,rail,74,154,-181.5,2,160,3);
// Extend the I/O bezel to the shield plane, 6 mm behind the PCB edge.
for (const x of [26,74]) box(rear,rail,x,154,-184.5,2,160,3);
box(rear,rail,50,235,-184.5,50,2,3);
// Open slots through Y=74 to clear the upper row of MSI display connectors.
box(rear,rail,0,14,-181.5,150,4,3);

const manifest = JSON.parse(readFileSync(new URL('../manifests/datum-manifest.json',import.meta.url),'utf8'));
const board = manifest.cases['M2-Round.glb'].derived.socket_mobo_itx;
const tray = part('C05_ITX_Tray',7);
const posts = itxPosts(board.translation.map(v => v * 1000), -1);
for (const y of new Set(posts.map(([y]) => y))) box(tray,rail,78,y,-94,3,12,172);
for (const [y,z] of posts) disk(tray,nickel,74.07,y,z,3,4.86).rotation.z = Math.PI/2;
for (const z of [-174,-14]) box(tray,rail,78,159,z,3,145,10);
// Reuse the expansion adapter's hole patterns. Rail travel and folds are estimates.
const coating = finish('Powder coated steel', 0x303239);
coating.roughness = .61;
function sheet(parent, x, z, w, d, holes, y = 244) {
  const outline = new T.Shape();
  outline.moveTo(-w/2,-d/2);
  outline.lineTo(w/2,-d/2);
  outline.lineTo(w/2,d/2);
  outline.lineTo(-w/2,d/2);
  outline.closePath();
  outline.holes.push(...holes);
  const g = new T.ExtrudeGeometry(outline,{depth:1,bevelEnabled:false,curveSegments:8});
  add(parent,coating,g.rotateX(-Math.PI/2),x,y,z);
}
function bracket(name,x,z,w,d,pattern) {
  const group = part('S01_'+name+'_Bracket',8);
  const opening = new T.Path();
  const a = w/2-10, b = d/2-11;
  opening.moveTo(-a,-b);
  opening.lineTo(a,-b);
  opening.lineTo(a,b);
  opening.lineTo(-a,b);
  opening.closePath();
  const holes = pattern.map(([u,v]) => new T.Path().absarc(-v,-u,1.9,0,2*Math.PI));
  sheet(group,x,z,w+3,d+2,[opening,...holes]);
  for (const sign of [-1,1]) box(group,coating,x+sign*(w/2+1),241,z,1,8,d+2,.4);
}
const sfx = [[-58,-26.4],[58,-26.4],[-58,26.4],[58,26.4]];
bracket('SFX',47.25,110.5,63.5,125,sfx);
bracket('Side',-47.25,107,63.5,125,sfx);
bracket('ATX',36,101,86,150,[[-69,-36],[69,-36],[-69,36],[62,36]]);
const rails = part('S04_Adjustable_Rails',2);
for (const x of [-52.5,52.5]) {
  const slots = [];
  for (const center of [-52.5,52.5]) {
    const slot = new T.Path();
    slot.absarc(0,center-30,2,Math.PI,2*Math.PI);
    slot.absarc(0,center+30,2,0,Math.PI);
    slot.closePath();
    slots.push(slot);
  }
  for (const z of [-94,0,94]) slots.push(new T.Path().absarc(0,z,1.8,0,2*Math.PI));
  sheet(rails,x,-60,10,202,slots,259);
}

const size = new T.Box3().setFromObject(scene,true).getSize(new T.Vector3());
assert.deepEqual(size.toArray().map(v=>Math.round(v*1000)),[166,262,372]);
// GLTFExporter reads its binary blob via the browser FileReader interface.
globalThis.FileReader = class {
  async readAsArrayBuffer(blob) {
    this.result = await blob.arrayBuffer();
    this.onloadend();
  }
};
const bytes = await new GLTFExporter().parseAsync(scene,{binary:true});

// ---- v2 sockets (meters, case frame; frames: X/Y/Z columns = datum axes expressed in case axes) ----
const q = (x,y,z,w) => [x,y,z,w];
const Q_PSU = q(0.5,-0.5,0.5,0.5);        // X_d=+Z, Y_d=-X (grille toward the +X mesh panel), Z_d=-Y (body hangs down)
const Q_FAN_TOP = q(1,0,0,0);              // RotX(pi): body grows toward -Y from the top panel
const Q_FAN_REAR = q(Math.SQRT1_2,0,0,Math.SQRT1_2); // RotX(+90): body grows +Z into the case
// Side rail, longitudinal Z, stack grows inward along +X.
const Q_RAD = q(0,0,-Math.SQRT1_2,Math.SQRT1_2);
const psu = { exclusiveGroup:'psu_main', followPartPrefix:'S01', spineFactor:0, extraTravel:[0,-0.02,0.03] };
const Q_FAN_BOTTOM = q(0,0,0,1);
const sockets = [
  board,
  { name:'socket_gpu_pcie', translation:[0.063,0.075,-0.0915], rotation:q(0,0,0,1),
    extras:{ mountInterface:IF.gpu, exclusiveGroup:'gpu_main', label:'수평 직결' } },
  { name:'socket_gpu_vertical', translation:[.004,.009,-.105], rotation:q(0,0,0,1),
    extras:{ mountInterface:'gpu.vertical.v1', exclusiveGroup:'gpu_main', label:'수직 라이저' } },
  { name:'socket_psu_sfx_side', translation:[-.04725,.244,.107], rotation:q(.5,.5,-.5,.5),
    extras:{ mountInterface:IF.psuSfx, ...psu } },
  // SFX / SFX-L: 125 x 63.5 face, flush to the right panel (X<=79) and the front inner face (Z<174)
  { name:'socket_psu_sfx', translation:[0.04725,0.244,0.1105], rotation:Q_PSU,
    extras:{ mountInterface:IF.psuSfx, compatibleInterfaces:[IF.psuSfx,IF.psuFlex], ...psu } },
  // ATX: 150 x 86 face, same plane (Y=244), body spans Y[104,244] X[-7,79] Z[26,176] -> clear of a 5090 at Y[13,89]
  { name:'socket_psu_atx', translation:[0.036,0.244,0.101], rotation:Q_PSU,
    extras:{ mountInterface:IF.psuAtx, ...psu } },
  { name:'socket_fan_top_1', translation:[0,0.259,-0.06], rotation:Q_FAN_TOP,
    extras:{ mountInterface:IF.fan, compatibleInterfaces:[IF.fan,'fan.140.v1'], zone:'top', sizes_mm:[120,140], max_thickness_mm:25, default_dir:'exhaust', rail_axis:[0,0,1], rail_min_mm:-30, rail_max_mm:30, followPartPrefix:'S04', spineFactor:0, extraTravel:[0,0.025,0] } },
  { name:'socket_fan_side_1', translation:[-.078,.16,-0.07], rotation:Q_RAD,
    extras:{ mountInterface:IF.fan, compatibleInterfaces:[IF.fan,'fan.140.v1'], zone:'side', sizes_mm:[120,140], max_thickness_mm:25, default_dir:'intake', exclusiveGroup:'side_bay', followPartPrefix:'P04', spineFactor:0, extraTravel:[-.025,0,0] } },
  { name:'socket_fan_side_2', translation:[-.078,.16,0.07], rotation:Q_RAD,
    extras:{ mountInterface:IF.fan, compatibleInterfaces:[IF.fan,'fan.140.v1'], zone:'side', sizes_mm:[120,140], max_thickness_mm:25, default_dir:'intake', exclusiveGroup:'side_bay', followPartPrefix:'P04', spineFactor:0, extraTravel:[-.025,0,0] } },
  { name:'socket_fan_bottom_1', translation:[0,0.008,-0.07], rotation:Q_FAN_BOTTOM,
    extras:{ mountInterface:IF.fan, compatibleInterfaces:[IF.fan,'fan.140.v1'], zone:'bottom', sizes_mm:[120,140], max_thickness_mm:25, default_dir:'intake', followPartPrefix:'P03', spineFactor:0, extraTravel:[0,-0.02,0] } },
  { name:'socket_fan_bottom_2', translation:[0,0.008,0.07], rotation:Q_FAN_BOTTOM,
    extras:{ mountInterface:IF.fan, compatibleInterfaces:[IF.fan,'fan.140.v1'], zone:'bottom', sizes_mm:[120,140], max_thickness_mm:25, default_dir:'intake', followPartPrefix:'P03', spineFactor:0, extraTravel:[0,-0.02,0] } },
  { name:'socket_rad_top', translation:[-.078,.16,0], rotation:Q_RAD,
    extras:{ mountInterface:IF.rad, compatibleInterfaces:[IF.rad,'rad.280.v1'], zone:'side', rad_support_mm:280, exclusiveGroup:'side_bay', followPartPrefix:'P04', spineFactor:0, extraTravel:[-.025,0,0] } },
  { name:'socket_fan_rear_1', translation:[-0.031,0.16,-0.18], rotation:Q_FAN_REAR,
    extras:{ mountInterface:IF.fan, compatibleInterfaces:['fan.92.v1',IF.fan], zone:'rear', sizes_mm:[92,120], max_thickness_mm:25, default_dir:'exhaust', rail_axis:[0,1,0], rail_min_mm:-30, rail_max_mm:30, followPartPrefix:'P07', spineFactor:0, extraTravel:[0,0,-0.03] } },
];
const normalized = normalizeGlbBuffer(Buffer.from(bytes), { mountInterface: IF.case, sockets, mateExtras:{ category:'case' } });
await writeFile(new URL('../../public/models/M2-Round.glb',import.meta.url),normalized);
