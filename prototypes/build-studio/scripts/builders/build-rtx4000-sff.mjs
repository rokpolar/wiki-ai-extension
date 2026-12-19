import { addRotorDetails, normalizeGpu, checkGpuBounds } from '../lib/gpu-rotor.mjs';
// Run from build-studio with node scripts/builders/build-rtx4000-sff.mjs.
// https://www.nvidia.com/en-us/products/workstations/rtx-4000-sff/
// 6.6 x 2.7 inches. Dual slot envelope 40 mm; details scaled from LP photos.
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
const L = 167.64, H = 68.58;
const groups = new Map();
function mat(name,color,metalness=.72,roughness=.36) {
  const m=new T.MeshStandardMaterial({color,metalness,roughness});
  m.name='SFF_'+name;
  groups.set(m,[]);
  return m;
}
const shell=mat('Alu_Anodized_Graphite',0x404145,.78,.39);
const rim=mat('Alu_Anodized_Charcoal',0x242529);
const blade=mat('Plastic_Matte_Impeller',0x32343a,.08,.47);
const dark=mat('Plastic_Matte_Cavity',0x16181d,0,.61);
const pcb=mat('PCB_Matte',0x1c2025,.05,.64);
const metal=mat('Steel_Powder_Nickel',0xbfc3c9,.75,.31);
const gold=mat('Copper_Pipe',0xe8b556,.87,.26);
const fin=mat('Heatsink_Fin_Black',0x393c40,.9,.29);
const perf=mat('Perf_Mesh',0x292c32);
const label=mat('Alu_Anodized_Satin',0xa89a79);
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
 [166,10],[166,67],[1,67]]),-.8,1.6);
for(const s of [-1,1]){
  for(let i=0;i<82;i++){
    const x=i<11?47.3+i:60.6+(i-11)*.96;
    box(gold,x,2.7,s*.833,.7,4.9,.066,.025);
    box(gold,x,5.58,s*.83,.22,.95,.06);
  }
}
box(rim,84,38.7,-1.82,165,56,2,.48);
for(const x of [6,37,95,130,160])for(const y of [14,62]){
  disk(metal,x,y,-2.9,1.37,.2,16);
  box(dark,x,y,-3.01,1.66,.36,.02);
}
for(let j=0;j<15;j++)box(fin,143,21+j*2.3,-2.89,26,.68,.12);
text('RTX 4000 SFF',13,H-.02,22,4,true);
// Flat shroud with a single intake and a notched trailing edge.
const cx=129,cy=45;
const face=shape([[1.6,11.4],[140,11.4],[143,15.6],[158,15.6],[161,11.4],
 [L-.42,11.4],[L-.42,H-.42],[1.6,H-.42]]);
face.holes.push(new T.Path().absarc(cx,cy,19.7,0,2*Math.PI,true));
plate(shell,face,34.8,1.76,.42);
box(rim,84,39,12,164,55,21);
box(shell,84,H-1,17.7,166,1.92,35,.43);
box(shell,70.6,12,17.8,138,1.9,35,.45);
box(rim,166.6,42,17.5,2,51,34,.55);
for(let i=0;i<23;i++)box(fin,167.57,19+i*2,17,.12,.65,29);
for(let i=0;i<38;i++)box(fin,53+i*1.32,40,29, .52,48,12);
disk(dark,cx,cy,24,21,2,80);
ring(rim,cx,cy,36,19.65,.81);
ring(fin,cx,cy,35.55,18.7,.28);
const scene=new T.Scene();
const basis=new T.Matrix4().set(0,-1,0,2.7, 0,0,-1,0, 1,0,0,-87.5, 0,0,0,1);
const fan=new T.Group();
fan.name='fan_rotor_1';
fan.position.set(cx,cy,30).applyMatrix4(basis).multiplyScalar(.001);
scene.add(fan);
addRotorDetails(groups, basis, fan, () => {
  disk(blade,cx,cy,30,9.25,10.8,72);
  ring(shell,cx,cy,35.4,9,.21);
  disk(rim,cx,cy,35.46,8.56,.12,72);
  for(let i=0;i<48;i++){
    const a=i*Math.PI/24;
    const path=new T.Shape();
    path.moveTo(9,0);path.bezierCurveTo(12,0,14,3,17.65,4.8);
    path.lineTo(17.78,4.47);path.bezierCurveTo(14,2.35,12,-.5,9,-.48);path.closePath();
    add(blade,new T.ExtrudeGeometry(path,{depth:9.9,bevelEnabled:true,bevelSize:.055,bevelThickness:.055,bevelSegments:2,curveSegments:7}),cx,cy,25,a);
  }
});
// Low-profile plate, folded tab, four miniDP sockets and UV-tiled exhaust.
box(metal,.71,34.29,17,1.02,H,39.84,.28);
box(metal,5,H-.46,17,10,.92,39.84,.2);
for(const z of [4,30]){
  box(rim,6,H-.035,z,5.9,.07,3);
  box(metal,2.1,4,z,3.3,7,8,.45);
}
box(rim,.84,39,24,1.24,50,19,.42);
const tile=new T.PlaneGeometry(48,17).rotateY(-Math.PI/2).rotateX(Math.PI/2);
const uv=tile.attributes.uv;
for(let i=0;i<4;i++)uv.setXY(i,uv.getX(i)*2.4,uv.getY(i)*.85);
add(perf,tile,.08,39,24);
for(let i=0;i<4;i++){
  const y=20+i*12;
  box(metal,.82,y,5,1.36,9.5,6.7,.55);
  box(dark,.10,y,5,.15,8.5,5,.05);
  box(metal,.01,y,4,.02,6.8,1);
  box(dark,.06,y,10,.12,6,1.8);
}
for(const y of [11,66])for(const z of [3,31]){
  add(rim,new T.CylinderGeometry(1.3,1.3,.36,16).rotateZ(Math.PI/2),.18,y,z);
}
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
for(const n of gpu.requiredNodes)assert(loaded.getObjectByName(n)?.isObject3D);
const bounds=new T.Box3().setFromObject(loaded,true);
const mm=bounds.getSize(new T.Vector3()).multiplyScalar(1000).toArray();
console.log({mm,tris,bytes:data.byteLength,required:gpu.requiredNodes});
assert(mm.every((v,i)=>Math.abs(v-[H,40,L][i])<=1));
checkGpuBounds(bounds, gpu);
assert(tris<=gpu.budgets.maxTris && data.byteLength<=1500000);
fs.writeFileSync('public/models/RTX-4000-SFF-Ada.glb',new Uint8Array(data));
