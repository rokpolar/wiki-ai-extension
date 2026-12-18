import { addRotorDetails, normalizeGpu, checkGpuBounds } from '../lib/gpu-rotor.mjs';
// node scripts/builders/build-w7500.mjs from build-studio.
// https://www.amd.com/en/products/graphics/workstations/radeon-pro/w7500.html
// 216 mm; use full-height and single-slot reference envelopes for the other axes.
// Local drafting coordinates: length from I/O, height from fingers, depth towards intake.
import * as T from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { mergeGeometries, mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js';
import { FontLoader } from 'three/addons/loaders/FontLoader.js';
import fs from 'node:fs';
import assert from 'node:assert/strict';

const rules = JSON.parse(fs.readFileSync('backend/data/asset_compat_rules.json'));
const {gpu} = rules.categories;
const L = 216, H = 111.15;
const groups = new Map();
function mat(name,color,metalness=.72,roughness=.36) {
  const m=new T.MeshStandardMaterial({color,metalness,roughness});
  m.name='SFF_'+name;
  groups.set(m,[]);
  return m;
}
const shell=mat('Alu_Anodized_Graphite',0x373336,.49,.52);
const rim=mat('Alu_Anodized_Charcoal',0x242529);
const blade=mat('Plastic_Matte_Impeller',0x32343a,.08,.47);
const dark=mat('Plastic_Matte_Cavity',0x16181d,0,.61);
const pcb=mat('PCB_Matte',0x1c2025,.05,.64);
const metal=mat('Steel_Powder_Nickel',0xbfc3c9,.75,.31);
const gold=mat('Copper_Pipe',0xe8b556,.87,.26);
const fin=mat('Heatsink_Fin_Black',0x393c40,.9,.29);
const perf=mat('Perf_Mesh',0x292c32);
const label=mat('Alu_Anodized_Satin',0xeeeae5,.26,.42);
function add(m,g,x,y,z,angle=0){
  g.rotateZ(angle).translate(x,y,z);
  groups.get(m).push(g);
}
function box(m,x,y,z,w,h,d,r=0,a=0){
  add(m,r?new RoundedBoxGeometry(w,h,d,1,r):new T.BoxGeometry(w,h,d),x,y,z,a);
}
function disk(m,x,y,z,r,d,n=32){
  add(m,new T.CylinderGeometry(r,r,d,n).rotateX(Math.PI/2),x,y,z);
}
function ring(m,x,y,z,r,w){
  add(m,new T.TorusGeometry(r,w,8,80),x,y,z);
}
function shape(points){
  return new T.Shape(points.map(([x,y])=>new T.Vector2(x,y)));
}
function plate(m,s,z,d,bevel=0){
  add(m,new T.ExtrudeGeometry(s,{depth:d,bevelEnabled:!!bevel,bevelThickness:bevel,
    bevelSize:bevel,bevelSegments:2,curveSegments:48}),0,0,z);
}
const font=new FontLoader().parse(JSON.parse(fs.readFileSync('node_modules/three/examples/fonts/helvetiker_bold.typeface.json')));
function text(str,x,y,z,size,top=false){
  const g=new T.ShapeGeometry(font.generateShapes(str,size),3);
  if(top)g.rotateX(-Math.PI/2);
  add(label,g,x,y,z);
}
// PCB, segmented x16 contacts and retention hook.
plate(pcb,shape([[1,10],[46.5,10],[46.5,0],[58.3,0],[58.3,7],[60.0,7],[60.0,0],
 [128.5,0],[128.5,10],[132,10],[132,3],[142,3],[144,7],[139,7],[139,10],
 [210,10],[210,109],[1,109]]),-.8,1.6);
for(const s of [-1,1]){
  for(let i=0;i<82;i++){
    const x=i<11?47.3+i:60.6+(i-11)*.96;
    box(gold,x,2.7,s*.833,.7,4.9,.066,.025);
    box(gold,x,5.58,s*.83,.22,.95,.06);
  }
}
// Exposed solder side, spring screws and surface components.
for(const x of [8,46,95,144,202])for(const y of [15,104]){
  disk(rim,x,y,-1.26,2.58,.91,16);
  disk(metal,x,y,-1.94,1.72,.49,16);
  box(dark,x,y,-2.22,2.4,.4,.1);
}
for(const x of [48,103])for(const y of [32,87]){
  disk(metal,x,y,-1.93,3.45,2.24);
  for(const a of [0,Math.PI/2])box(rim,x,y,-3.06,3.62,.68,.18,0,a);
}
for(let i=0;i<24;i++){
  const x=17+(i%12)*15,y=i<12?23:94;
  box(dark,x,y,-1.48,10,5,1.38);
  for(let k=0;k<6;k++)box(metal,x-4+k*1.6,y+3,-1.03,.74,1.6,.46);
}
for(let i=0;i<38;i++){
  box(fin,16+i*3,62,7,1.2,89,12);
  box(metal,49+i*2,8.6,.94,.83,1.45,.28);
}
box(rim,108.5,H-.85,8.6,214,1.7,15.4,.32);
box(rim,108.5,15,8.6,214,1.7,15.4,.32);
box(rim,214.9,62,8.55,2,95,15.5,.4);
for(let i=0;i<31;i++)box(fin,215.94,19+i*2.8,8.6,.12,1.4,12);
const cx=174,cy=62;
const cover=shape([[1.8,14.6],[215.5,14.6],[215.5,H-.5],[1.8,H-.5]]);
cover.holes.push(new T.Path().absarc(cx,cy,27.6,0,Math.PI*2,true));
plate(shell,cover,14.6,1.79,.4);
disk(dark,cx,cy,2.1,30,2.35,80);
ring(rim,cx,cy,15.84,27.35,.87);
ring(label,cx,cy,16.46,28.28,.39);
const scene=new T.Scene();
const basis=new T.Matrix4().set(0,-1,0,2.7, 0,0,-1,0, 1,0,0,-87.5, 0,0,0,1);
const fan=new T.Group();
fan.name='fan_rotor_1';
fan.position.set(cx,cy,9.45).applyMatrix4(basis).multiplyScalar(.001);
scene.add(fan);
addRotorDetails(groups, basis, fan, () => {
  disk(blade,cx,cy,9.45,13.4,12.55,64);
  disk(shell,cx,cy,15.8,12.85,.21,64);
  for(let i=0;i<3;i++){
    const a=i*Math.PI*2/3+Math.PI;
    box(metal,cx+7.3*Math.cos(a),cy+7.3*Math.sin(a),15.94,5.2,1,.06,0,a);
  }
  for(let i=0;i<32;i++){
    const path=new T.Shape();
    path.moveTo(13,0);
    path.bezierCurveTo(17,0,22,2.9,24.5,9);
    path.lineTo(24.9,8.52);
    path.bezierCurveTo(22,2.25,17,-1,13,-1);
    path.closePath();
    add(blade,new T.ExtrudeGeometry(path,{depth:11.7,bevelEnabled:true,bevelSize:.1,
      bevelThickness:.09,bevelSegments:2,curveSegments:9}),cx,cy,3.4,Math.PI*i/16);
  }
});
// Mirrored painted traces, interrupted at the intake. No mirrored node scales.
function decal(points) {
  add(label,new T.ShapeGeometry(shape(points)),0,0,16.81);
}
for(const sign of [1,-1]){
  const stripe=pts=>decal(pts.map(([x,y])=>[x,cy+sign*y]));
  stripe([[1.7,39],[108,39],[133,29],[126,29.6],[105,36.5],[1.7,36.5]]);
  stripe([[108,34.6],[113,34.6],[135,27.2],[161,27.2],[155.8,22],[132,22]]);
  stripe([[187,27.2],[204,27.2],[215.4,34],[215.4,31],[204,22],[192.2,22]]);
  stripe([[205,28.8],[215.4,36.8],[215.4,35],[207,28.8]]);
  const arc=new T.RingGeometry(29.1,31.3,48,1,sign*Math.PI/2-.69,1.38);
  add(label,arc,cx,cy,16.84);
}
function marking(str,x,y,w,h,faceFont=font){
  const g=new T.ShapeGeometry(faceFont.generateShapes(str,1),4);
  g.computeBoundingBox();
  const size=g.boundingBox.getSize(new T.Vector3());
  g.scale(w/size.x,h/size.y,1);
  add(label,g,x,y,16.84);
}
const light=new FontLoader().parse(JSON.parse(fs.readFileSync('node_modules/three/examples/fonts/helvetiker_regular.typeface.json')));
marking('AMD',22,70.5,24,6.8);
decal([[47.5,77.3],[54.6,77.3],[54.6,70.5],[52.6,72.5],[52.6,75.3],[49.5,75.3]]);
decal([[47.5,70.5],[47.5,73.5],[49.4,75],[49.4,72.5],[52,72.5],[50,70.5]]);
marking('R A D E O N',22,58,66,8.6);
marking('PRO W7500',22,45.3,66,8.7,light);
text('AMD',83,7.2,.83,2.4);
// Four full-size DisplayPort openings and one planar SFF vent.
box(metal,.94,H/2,6.84,1.12,H,19.98,.18);
box(metal,5,H-.55,6.84,10,1.1,19.98,.18);
for(let i=0;i<4;i++){
  const y=17+20*i;
  box(rim,1.9,y,6.6,3.6,17,6.7,.49);
  box(metal,.26,y,6.6,.46,16.4,6.1,.16);
  box(dark,.07,y,6.6,.12,15.4,5.1);
  box(fin,.05,y,5.95,.1,12.8,1.32);
  for(let j=0;j<10;j++)box(gold,.015,y-5.4+j*1.2,6.64,.03,.55,.26);
}
const tile=new T.PlaneGeometry(20,13).rotateY(-Math.PI/2).rotateX(Math.PI/2);
const uv=tile.attributes.uv;
for(let i=0;i<4;i++)uv.setXY(i,uv.getX(i),uv.getY(i)*.65);
add(perf,tile,.31,97,6.8);
// Bake the right-handed coordinate transform. Gold contact midpoint = (0,0,0).
for(const [material,parts] of groups){
  if(!parts.length)continue;
  const g=mergeGeometries(parts.map(p=>p.index?p.toNonIndexed():p));
  if(material!==perf)g.deleteAttribute('uv');
  const model=mergeVertices(g,1e-5).applyMatrix4(basis).scale(.001,.001,.001);
  const mesh=new T.Mesh(model,material);
  mesh.name=material.name.slice(4);
  scene.add(mesh);
}
globalThis.FileReader=class {
  async readAsArrayBuffer(blob){this.result=await blob.arrayBuffer();this.onloadend();}
};
const data=normalizeGpu(await new GLTFExporter().parseAsync(scene,{binary:true}), gpu);
const {scene:loaded}=await new GLTFLoader().parseAsync(data,'');
let tris=0;
loaded.traverse(o=>{
  assert(o.scale.toArray().every(v=>v>0));
  if(!o.isMesh)return;
  tris+=o.geometry.index.count/3;
  assert(rules.standardMaterialPrefixes.some(p=>o.material.name.startsWith(p)));
  assert(o.material.roughness>=.04 && o.material.color.getHex()>=0x16181d);
});
for(const n of gpu.requiredNodes)assert(loaded.getObjectByName(n) && !loaded.getObjectByName(n).isMesh);
const bounds=new T.Box3().setFromObject(loaded,true);
const mm=bounds.getSize(new T.Vector3()).multiplyScalar(1000).toArray();
console.log({mm,tris,bytes:data.byteLength,required:gpu.requiredNodes});
assert(mm.every((v,i)=>Math.abs(v-[H,20,L][i])<=1));
checkGpuBounds(bounds, gpu);
assert(tris<=gpu.budgets.maxTris && data.byteLength<=1500000);
fs.writeFileSync('public/models/Radeon-PRO-W7500.glb',new Uint8Array(data));
