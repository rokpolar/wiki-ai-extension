import { addRotorDetails, normalizeGpu, checkGpuBounds } from '../lib/gpu-rotor.mjs';
// Run node scripts/builders/build-msi-inspire.mjs from the Build Studio directory.
// https://www.msi.com/Graphics-Card/GeForce-RTX-5080-16G-INSPIRE-3X-OC/Specification
// Exterior 288 x 112 x 50 mm. Detail positions scaled from MSI gallery views.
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
const L = 288, H = 112;
const groups = new Map();
function mat(name,color,metalness=.72,roughness=.36) {
  const m=new T.MeshStandardMaterial({color,metalness,roughness});
  m.name='SFF_'+name;
  groups.set(m,[]);
  return m;
}
const shell=mat('Alu_Anodized_Graphite',0xd2bba1,.72,.37);
const rim=mat('Alu_Anodized_Charcoal',0x242529);
const blade=mat('Plastic_Matte_Impeller',0x25262a,.17,.54);
const dark=mat('Plastic_Matte_Cavity',0x16181d,0,.61);
const pcb=mat('PCB_Matte',0x1c2025,.05,.64);
const metal=mat('Steel_Powder_Nickel',0xbfc3c9,.75,.31);
const gold=mat('Copper_Pipe',0xe8b556,.87,.26);
const fin=mat('Heatsink_Fin_Black',0x393c40,.9,.29);
const perf=mat('Perf_Mesh',0x292c32);
const label=mat('Alu_Anodized_Satin',0x191b20,.04,.76);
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
 [163,10],[163,109],[1,109]]),-.8,1.6);
for(const s of [-1,1]){
  for(let i=0;i<82;i++){
    const x=i<11?47.3+i:60.6+(i-11)*.96;
    box(gold,x,2.7,s*.833,.7,4.9,.066);
    box(gold,x,5.58,s*.83,.22,.95,.06);
  }
}
const champagne=mat('Alu_Anodized_ChampagneEdge',0xb49779,.81,.33);
const gloss=mat('Alu_Anodized_Hub',0x55545a,.88,.24);
const centers=[48,143,238];
const cy=61.5;
// The shroud has three functional intake openings. Only the small exhaust uses Perf_Mesh.
const cover=shape([[2,18],[7,12],[285,12],[287,14],[287,109],[285,111],[7,111],[2,105]]);
for(const x of centers)cover.holes.push(new T.Path().absarc(x,cy,45.4,0,2*Math.PI,true));
plate(shell,cover,44.55,1.84,.55);
for(const x of centers){
  ring(rim,x,cy,44.7,45.2,.63);
  disk(dark,x,cy,26.5,13,3);
  for(const angle of [0,Math.PI/2,Math.PI,3*Math.PI/2]){
    box(rim,x+26*Math.cos(angle),cy+26*Math.sin(angle),26,39,3,2,0,angle);
  }
}
for(const y of [13,110]){
  box(rim,144,y,38.5,284,2.8,12.8,.5);
  box(champagne,144,y,45.3,282,2.9,1.2,.34);
}
// Vertical fin stacks, pipe bends and flow-through section behind the third fan.
for(const [start,end] of [[6,127],[164,282]]){
  for(let x=start;x<end;x+=1.68)box(fin,x,61,14,.57,95,20);
  for(const y of [17,104])box(dark,(start+end)/2,y,15,end-start,1,1.3);
}
for(const y of [25,42,59,76,93]){
  add(gloss,new T.CylinderGeometry(2.7,2.7,263,12).rotateZ(Math.PI/2),148,y,12);
}
box(rim,285.5,61,21.2,4,98,46,.95);
box(shell,287.5,61,39.5,1,98,13,.3);
for(const y of [21,48,75,102]){
  add(gold,new T.CylinderGeometry(1.75,1.75,.3,16).rotateZ(Math.PI/2),287.7,y,8);
  add(dark,new T.CylinderGeometry(1.18,1.18,.1,16).rotateZ(Math.PI/2),287.9,y,8);
}
// Rear plate is assembled from rails around the large rectangular reliefs.
box(shell,84,61,-1.89,164,99,2.15,.7);
for(const y of [15,43,107])box(shell,226,y,-1.89,121,7,2.15,.4);
for(const [x,y,w,h] of [[169,61,7,94],[279,61,12,94],[204,30,6,26],[240,75,8,60],[259,75,30,7]]){
  box(shell,x,y,-1.89,w,h,2.15,.4);
}
for(const x of [9,124,280])for(const y of [17,105]){
  disk(rim,x,y,-2.86,2.55,.4,16);
  disk(metal,x,y,-3,1.65,.12,16);
  for(const a of [.7,2.27])box(dark,x,y,-3.03,2.4,.5,.06,0,a);
}
function inscription(str,x,y,z,width,height,back=false,m=label){
  const g=new T.ShapeGeometry(font.generateShapes(str,1),3);
  g.computeBoundingBox();
  const d=g.boundingBox.getSize(new T.Vector3());
  g.scale(width/d.x,height/d.y,1);
  g.rotateX(back?Math.PI:-Math.PI/2);
  add(m,g,x,y,z);
}
inscription('GEFORCE RTX',25,26,-3,87,9,true);
inscription('MSI',108,83,-3,36,12,true);
// Windowed side rail and recessed 16-pin connector.
box(shell,226,110.6,3.7,120,2.5,13.4,.44);
for(const z of [19,29])box(shell,226,110.6,z,120,2.5,2,.3);
for(const x of [168,201,259,284])box(shell,x,110.6,19,3,2.5,20);
inscription('GEFORCE RTX',178,111.92,8.9,96,9.5);
inscription('MSI',27,111.52,43.6,31,9,false,metal);
box(shell,65,109.9,0,124,3.7,5,.5);
box(dark,148,103,6,22,12,11,.65);
for(let i=0;i<6;i++)for(const z of [3.8,8.2]){
  box(blade,140+i*3.2,109.12,z,2.8,.28,3.4);
  box(gold,140+i*3.2,109.3,z,1.07,.14,1.35);
}
for(let i=0;i<4;i++)box(metal,145+2*i,109.1,11,.94,.36,.63);
// I/O bracket, three DP and one HDMI, plus planar vent.
box(metal,1,56,16,1.2,112,37,.24);
box(metal,6,111.35,16,12,1.3,37,.28);
for(let i=0;i<4;i++){
  const y=24+i*19;
  box(rim,1.8,y,5,3.4,16,7,.35);
  box(metal,.24,y,5,.4,15.7,6.4,.16);
  box(dark,.075,y,5,.12,i===3?13:14.7,5);
  box(fin,.045,y,4.6,.09,11.8,1.18);
  for(let j=0;j<10;j++)box(gold,.015,y-5+j*1.1,5.22,.03,.5,.26);
}
const tile=new T.PlaneGeometry(78,18).rotateY(-Math.PI/2).rotateX(Math.PI/2);
const uv=tile.attributes.uv;
for(let i=0;i<4;i++)uv.setXY(i,uv.getX(i)*3.9,uv.getY(i)*.9);
add(perf,tile,.25,57,22);
for(const y of [10,101])add(rim,new T.CylinderGeometry(2,2,.5,16).rotateZ(Math.PI/2),.25,y,21);
// Shared impeller buffers, seven swept vanes with three short trailing-edge ridges.
const scene=new T.Scene();
const basis=new T.Matrix4().set(0,-1,0,2.7, 0,0,-1,0, 1,0,0,-87.5, 0,0,0,1);
const port=new T.Object3D();
port.name='port_12v2x6';
port.rotation.y=-Math.PI/2;
port.position.set(148,109.4,6).applyMatrix4(basis).multiplyScalar(.001);
scene.add(port);
function rotor(){
  const items=[];
  function point(t,v,h=0){
    const radius=13+31*t-2.8*t**9*(2*v-1)**8;
    const a=.14*t+.63*t*t+v*(.94-.24*t);
    return new T.Vector3(radius*Math.cos(a),radius*Math.sin(a),29+v*(14-2*t)+8*v*(1-v)+h);
  }
  const pos=[],idx=[],N=18,M=12,row=M+1,layer=(N+1)*row;
  for(const h of [0,-1])for(let i=0;i<=N;i++)for(let j=0;j<=M;j++){
    pos.push(...point(i/N,j/M,h).toArray());
  }
  function quad(a,b,c,d){idx.push(a,b,c,a,c,d);}
  for(let i=0;i<N;i++)for(let j=0;j<M;j++){
    const k=i*row+j,b=k+layer;
    quad(k,k+row,k+row+1,k+1);
    quad(b,b+1,b+row+1,b+row);
  }
  const edge=(a,b)=>quad(a,a+layer,b+layer,b);
  for(let i=0;i<N;i++){
    edge(i*row,(i+1)*row);
    edge((i+1)*row+M,i*row+M);
  }
  for(let j=0;j<M;j++){
    edge(j+1,j);
    edge(N*row+j,N*row+j+1);
  }
  const g=new T.BufferGeometry();
  g.setAttribute('position',new T.Float32BufferAttribute(pos,3));
  g.setIndex(idx);g.computeVertexNormals();
  for(let i=0;i<7;i++){
    const a=i*Math.PI*2/7;
    items.push(g.clone().rotateZ(a));
    for(let j=0;j<3;j++){
      const pts=Array.from({length:7},(_,k)=>point(.72+k*.045,.92-.065*j-.29*k/6,.09));
      items.push(new T.TubeGeometry(new T.CatmullRomCurve3(pts),7,.2,4,false).rotateZ(a));
    }
  }
  for(const p of items)p.deleteAttribute('uv');
  return mergeGeometries(items);
}
const impeller=rotor().rotateX(Math.PI/2).rotateY(-Math.PI/2);
// Draft X -> +Z, Y -> -X, Z -> -Y.
impeller.scale(.001,.001,.001);
for(const x of centers){
  const fan=new T.Mesh(impeller,blade);
  fan.name='Impeller-'+x;
  fan.position.set(x,cy,0).applyMatrix4(basis).multiplyScalar(.001);
  scene.add(fan);
  addRotorDetails(groups, basis, fan, () => {
    disk(blade,x,cy,35.3,14.4,17,48);
    disk(gloss,x,cy,43.93,13.7,.25,48);
    ring(metal,x,cy,44,13.9,.26);
    for(let j=0;j<6;j++){
      const sector=new T.CircleGeometry(13.6,9,j*Math.PI/3,.54);
      add(j%2?rim:blade,sector,x,cy,44.08);
    }
  });
}
for(const [material,parts] of groups){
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
for(const n of [...gpu.requiredNodes,'port_12v2x6'])assert(loaded.getObjectByName(n) && !loaded.getObjectByName(n).isMesh);
const bounds=new T.Box3().setFromObject(loaded,true);
const mm=bounds.getSize(new T.Vector3()).multiplyScalar(1000).toArray();
console.log({mm,tris,bytes:data.byteLength,required:gpu.requiredNodes});
assert(mm.every((v,i)=>Math.abs(v-[H,50,L][i])<=1));
checkGpuBounds(bounds, gpu);
assert(tris<=gpu.budgets.maxTris && data.byteLength<=1500000);
fs.writeFileSync('public/models/MSI-RTX-5080-INSPIRE-3X-OC.glb',new Uint8Array(data));
