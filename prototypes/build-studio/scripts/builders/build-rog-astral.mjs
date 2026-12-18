import { addRotorDetails, normalizeGpu, checkGpuBounds } from '../lib/gpu-rotor.mjs';
// Run node scripts/builders/build-rog-astral.mjs from build-studio.
// https://rog.asus.com/kr/graphics-cards/graphics-cards/rog-astral/rog-astral-rtx5090-o32g-gaming/spec/
// Dimensions per ASUS, local feature locations scaled from the front, side and rear photos.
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
const L = 357.6, H = 149.3;
const groups = new Map();
function mat(name,color,metalness=.72,roughness=.36) {
  const m=new T.MeshStandardMaterial({color,metalness,roughness});
  m.name='SFF_'+name;
  groups.set(m,[]);
  return m;
}
const shell=mat('Alu_Anodized_Graphite',0x49484c,.63,.43);
const rim=mat('Alu_Anodized_Charcoal',0x242529);
const blade=mat('Plastic_Matte_Impeller',0x202024,.04,.59);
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

function shape(points){
  return new T.Shape(points.map(([x,y])=>new T.Vector2(x,y)));
}
function plate(m,s,z,d,bevel=0){
  add(m,new T.ExtrudeGeometry(s,{depth:d,bevelEnabled:!!bevel,bevelThickness:bevel,
    bevelSize:bevel,bevelSegments:2,curveSegments:28}),0,0,z);
}
const font=new FontLoader().parse(JSON.parse(fs.readFileSync('node_modules/three/examples/fonts/helvetiker_bold.typeface.json')));
const scene=new T.Scene();
const basis=new T.Matrix4().set(0,-1,0,2.7, 0,0,-1,0, 1,0,0,-87.5, 0,0,0,1);
// Reuse repeated fin, contact and SMD buffers in small batches. This keeps
// the mesh editable and avoids a separate draw call for every single fin.
function repeat(name,count,spacing,make){
  const base=new Map([...groups].map(([m,parts])=>[m,parts.length]));
  make();
  for(const [m,parts] of groups){
    const section=parts.splice(base.get(m));
    if(!section.length)continue;
    const g=mergeGeometries(section.map(p=>p.index?p.toNonIndexed():p));
    g.deleteAttribute('uv');
    const shared=mergeVertices(g,1e-5).applyMatrix4(basis).scale(.001,.001,.001);
    for(let i=0;i<count;i++){
      const part=new T.Mesh(shared,m);
      part.name=name+'-'+m.name+'-'+i;
      part.position.z=spacing*i*.001;
      scene.add(part);
    }
  }
}
function finishSection(section){
  for(const [material,parts] of groups){
    if (!parts.length)continue;
    const g=mergeGeometries(parts.map(p=>p.index?p.toNonIndexed():p));
    if(material!==perf)g.deleteAttribute('uv');
    const model=mergeVertices(g,1e-5).applyMatrix4(basis).scale(.001,.001,.001);
    const mesh=new T.Mesh(model,material);
    mesh.name=section+"-"+material.name.slice(4);
    parts.length=0;
    scene.add(mesh);
  }
}
// PCB, segmented x16 contacts and retention hook.
plate(pcb,shape([[1,10],[46.5,10],[46.5,0],[58.3,0],[58.3,7],[60.0,7],[60.0,0],
 [128.5,0],[128.5,10],[132,10],[132,3],[142,3],[144,7],[139,7],[139,10],
 [217,10],[217,144],[1,144]]),-.8,1.6);
function contacts(start,pitch,n){
  for(const side of [-1,1])for(let i=0;i<n;i++){
    const x=start+pitch*i;
    box(gold,x,2.7,side*.833,.7,4.9,.066);
    box(gold,x,5.58,side*.83,.22,.95,.06);
  }
}
contacts(47.3,1,11);
repeat('PCIe',7,9.6,()=>contacts(60.6,.96,10));
contacts(127.8,.96,1);
function inscription(str,x,y,z,width,height,back=false,m=label){
  const g=new T.ShapeGeometry(font.generateShapes(str,1),3);
  g.computeBoundingBox();
  const d=g.boundingBox.getSize(new T.Vector3());
  g.scale(width/d.x,height/d.y,1);
  g.rotateX(back?Math.PI:-Math.PI/2);
  add(m,g,x,y,z);
}
const satin=mat('Alu_Anodized_Titanium',0xb8b5b6,.68,.37);
const white=mat('Plastic_Matte_Pearl',0xeeeef0,.07,.47);

const centers=[62,176,293],cy=80;
function opening(outline,x,r){
  outline.holes.push(new T.Path().absarc(x,cy,r,0,Math.PI*2,true));
}
function beam(m,x,y,u,v,z,w,d){
  box(m,(x+u)/2,(y+v)/2,z,Math.hypot(x-u,y-v),w,d,0,Math.atan2(v-y,u-x));
}
finishSection('PCB');
// Bevelled die-cast surround: a hollow rectangular section with clipped corners.
function oct(x0,y0,x1,y1,c){
  return [[x0,y0+c],[x0+c,y0],[x1-c,y0],[x1,y0+c],
    [x1,y1-c],[x1-c,y1],[x0+c,y1],[x0,y1-c]];
}
function frame(m,out,inside,z,h,b=0){
  const outline=shape(out);
  outline.holes.push(shape(inside));
  plate(m,outline,z,h,b);
}
frame(shell,oct(2.4,11.55,357.1,148.75,8),oct(6.5,19,352,140.9,5),55,16.5,.5);
frame(rim,oct(5.6,17.4,353,142.6,6),oct(8.1,20.5,350,139.5,4),53.8,4);
// Concave left edge hides behind the first intake. The metal panel stops
// at the third fan instead of bridging across its flow path.
const panel=shape([[6,26],[11,22],[282,22],[282,25],[236,69],[236,106],[207,138],[11,138],[6,133]]);
for(const x of centers.slice(0,2))opening(panel,x,53.4);
plate(satin,panel,53.1,7.8,.26);
for(const y of [35,125]){
  beam(shell,93,y,144,y,61.22,.48,.09);
  beam(shell,206,y,224,y,61.22,.48,.09);
}
for(const s of [-1,1]){
  const trim=pts=>pts.map(([x,y])=>[x,cy+s*y]);
  plate(rim,shape(trim([[15,30],[15,53],[20,56],[42,56],[29,54],[18,50]])),61.2,.15);
}
plate(shell,shape([[98,135],[131,135],[138,128],[105,128]]),61.2,.38);
plate(white,shape([[100,134.3],[130.6,134.3],[136.3,128.7],[105.7,128.7]]),61.6,.18);
function printLine(str,x,y,z,w,h,m,angle=0){
  const g=new T.ShapeGeometry(font.generateShapes(str,1),2);
  g.computeBoundingBox();
  const d=g.boundingBox.getSize(new T.Vector3());
  add(m,g.scale(w/d.x,h/d.y,1),x,y,z,angle);
}
printLine('REPUBLIC OF',112,131.9,61.81,16,1.6,label);
printLine('GAMERS',112,129.5,61.81,11,1.6,label);
plate(shell,shape([[193,141],[212,141],[245,109],[241,103],[206,133],[199,133]]),61.3,9.8,.32);
plate(shell,shape([[320,30],[326,36],[345,16],[332,16]]),61.3,9.8,.32);
for(const y of [14,145.6]){
  box(rim,179,y,51.8,340,5.4,5.5);
  box(shell,179,y,57,340,6.4,7,.45);
}
// Vented end return with a clear passage between two structural crossbars.
box(shell,6.5,80,31.5,8.4,123,52,.55);
for(const z of [1.8,61])box(shell,353,80,z,8.65,123,11,.52);
for(const y of [15.5,144.5])box(shell,352.8,y,33,8.7,9.3,59,.68);
box(rim,345,80,36,2,115,7);
for(const y of [40,80,120]){
  add(gold,new T.CylinderGeometry(1.75,1.75,.38,16).rotateZ(Math.PI/2),357.35,y,2);
  add(dark,new T.CylinderGeometry(1.16,1.16,.1,12).rotateZ(Math.PI/2),357.55,y,2);
}
finishSection('Housing');
// Split fin banks. Folded top and bottom lips, dark nickel vapor chamber
// and formed heatpipe returns visible through the central channel.
box(satin,110,78,6.7,186,116,9,1.2);
for(const [start,end,base,count] of [[14,210,10,13],[242,344,16,7]]){
  repeat('Fins-'+start,count,9*1.64,()=>{
  for(let i=0;i<9;i++){
    const x=start+i*1.64;
    box(fin,x,80,(base+51)/2,.34,124,51-base);
    box(rim,x+.22,141.7,(base+51)/2,.66,.55,50-base);
    box(fin,x+.46,80,50.8,1.22,123,.4);
  }
  });
  for(const y of [21,139])box(rim,(start+end)/2,y,22,end-start,1.8,1.7);
}
for(let i=0;i<8;i++){
  const y=26+i*14;
  const path=new T.CatmullRomCurve3([[28,y,13],[190,y,13],[207,y,14],[223,y,21+i%2*9],[241,y,24+i%2*9],[332,y,24+i%2*9]].map(p=>new T.Vector3(...p)));
  add(satin,new T.TubeGeometry(path,18,2.85,8,false),0,0,0);
}
finishSection('Heatsink');
// Rear shield has open triangular corners at the fourth fan. The cast
// diagonal struts and upper/lower lips are separate from the backplate.
const back=shape([[4,16],[9,11],[348,11],[356,19],[356,140],[348,148],[245,148],[241,141],[218,141],[214,148],[10,148],[4,141]]);
opening(back,293,54.2);
back.holes.push(shape(oct(86,54,133,100,5)));
for(const s of [-1,1])back.holes.push(shape([[323,55],[343,59],[347,55],[347,29],[343,25]].map(([x,y])=>[x,80+s*y])));
plate(shell,back,-2.88,1.8,.12);
function screw(x,y,r=2.1,z=-3.76){
  disk(label,x,y,z+.35,r+.48,.72,16);
  disk(metal,x,y,z,r,.21,16);
  for(const a of [.75,2.32])box(dark,x,y,z-.15,1.47*r,.39,.095,0,a);
}
for(const [x,y] of [[10,19],[10,140],[349,19],[349,140],[230,51],[230,106]])screw(x,y,3);
for(const y of [17.5,141.5]){
  beam(rim,20,y,205,y,-3.07,1.25,.14);
  for(const x of [39,85,157])screw(x,y,1.14,-3.5);
}
beam(rim,16,21,16,138,-3.09,1,.1);
for(const [x,y,u,v] of [[18,40,113,135],[18,99,57,138],[120,25,139,44],[141,25,187,71],[146,89,193,136],[150,89,195,134],[174,89,209,124],[191,45,218,72],[90,30,167,30]]){
  beam(satin,x,y,u,v,-3.06,.32,.065);
}
for(const y of [15,143])beam(rim,205,y,247,y===15?56:102,-3.18,2,.32);
const clamp=[[0,0],[10,0],[10,14],[16,18],[58,18],[64,14],[64,0],[74,0],[74,27],[70,33],[70,56],[74,62],[74,89],[64,89],[64,75],[58,71],[16,71],[10,75],[10,89],[0,89],[0,62],[4,56],[4,33],[0,27]];
frame(rim,clamp.map(([x,y])=>[x+73,y+32]),oct(87,55,133,99,7),-3.72,.54,.15);
frame(label,oct(85,53,135,101,8),oct(87,55,133,99,7),-3.94,.38);
for(const x of [78,142])for(const y of [37,116])screw(x,y,2.5,-3.8025);
box(pcb,110,77,-1,45,43,.4);
function pads(i){
  for(let j=0;j<14;j++){
  if(Math.abs(i-7.5)+Math.abs(j-6.5)>12)continue;
  const x=90.5+i*2.6,y=58.8+j*2.78;
  box((i+j)%5?metal:gold,x,y,-1.52,1.9,1.74,.6);
  box(i<3||i>12?rim:gold,x,y,-1.96,.98,1.72,.42);
}
}
for(const i of [0,1,2,13,14,15])pads(i);
repeat('Decoupling',5,5.2,()=>{pads(3);pads(4);});
inscription('A  S  T  R  A  L',169,79,-3.17,53,3.45,true,metal);
const rearText=new T.ShapeGeometry(font.generateShapes('GEFORCE RTX',9),2);
add(metal,rearText.rotateX(Math.PI),6,31,-3.18,Math.PI/2);
finishSection('Backplate');
// Side lettering, light pipe and recessed socket.
box(shell,182,147.75,61,329,2.6,15);
inscription('GEFORCE RTX',32,149.3,66,115,10,false,white);
box(metal,269,149.10,57.6,145,.35,6.5);
inscription('R E P U B L I C   O F   G A M E R S',202,149.3,59,133,3,false,label);
for(let i=0;i<18;i++){
  const led=mat(i===0?'LED_ARGB':'LED_RGB_Astral_'+i,0x211b2b,0,.21);
  led.emissive.setHSL(.657+i*.008,1,.5).multiplyScalar(3.2);
  box(led,15+(i+.5)*18.32,147.2,50.14,18.32,4.0,6.3);
}
finishSection('Lightbar');
// Keyed connector, flush mouth. Pins are recessed below the mating plane.
box(dark,230,136.4,6.6,22,9,11.6,.5);
for(const x of [219.35,240.65])box(blade,x,142.85,6.6,.7,4.9,11.6);
for(const z of [1.15,6.45,11.1])box(blade,230,142.9,z,21,4.8,.68);
for(let i=0;i<=6;i++)box(blade,220.1+i*3.3,142.9,6.2,.54,4.8,9.8);
for(let i=0;i<6;i++)for(const z of [3.8,8.7]){
  const x=221.75+3.3*i;
  box(gold,x,141.69,z,1,2.2,1.24);
  if((i%2===1)===(z>6))box(rim,x+1.08,143,z+1.46,.95,4.4,.85);
}
box(rim,230,142,12.29,13.2,6.5,2.31);
for(let i=0;i<4;i++)box(metal,226.25+2.5*i,145.21,12.27,.81,.18,.61);
finishSection('Power');
// Stamped I/O plate, three DisplayPorts and two HDMI sockets.
// Project a polygon onto the YZ plane, outward normal -X.
function ioPlate(m,p,x,depth){
  const g=new T.ExtrudeGeometry(shape(p),{depth,bevelEnabled:false});
  add(m,g.rotateY(-Math.PI/2),x,0,0);
}
ioPlate(metal,[[-2,9],[0,7],[0,1],[8,1],[8,8],[25,8],[25,1],[33,1],[33,7],[37,11],[37,119],[33,123],[-2,123]],1.9,1.2);
box(metal,6,123,17,12,1.3,39);
for(const [y,z,hdmi] of [[24,4,true],[45,4,false],[66,4,false],[87,4,false],[24,25,true]]){
  const w=hdmi?7.2:7.7;
  const path=hdmi?[[-3,-w+1.5],[-1.5,-w],[3,-w],[3,w],[-1.5,w],[-3,w-1.5]]:
    [[-3,-w],[3,-w],[3,w-2],[1,w],[-3,w]];
  for(const [m,k,offset] of [[rim,1.17,1.2],[metal,1.07,.6],[dark,.95,.32]]){
    ioPlate(m,path.map(([a,b])=>[z+a*k,y+b*k]),offset,offset*.67);
  }
  box(fin,.08,y,z-.6,.14,11.8,1.18);
  for(let j=0;j<10;j++)box(gold,.02,y-5.2+j*1.16,z+.05,.04,.55,.23);
}
for(const y of [25,46,67,88,100]){
  add(rim,new T.CylinderGeometry(2.13,2.13,.52,16).rotateZ(Math.PI/2),.54,y,13.6);
  add(satin,new T.CylinderGeometry(1.56,1.56,.3,12).rotateZ(Math.PI/2),.22,y,13.6);
  box(dark,.04,y,13.6,.08,2.1,.42);
  box(dark,.04,y,13.6,.08,.42,2.1);
}
// Nickel dividers across the exhaust and oblique end louvres.
for(let i=0;i<=8;i++)box(metal,.17,38.6+i*7.6,25,.23,1.72,16.7);
for(let i=0;i<3;i++){
  const slot=new T.BoxGeometry(.22,29-i*5,3.1).rotateX(-.79);
  add(dark,slot,2.15,108+i*5,44+i*4);
}
const tile=new T.PlaneGeometry(61,16).rotateY(-Math.PI/2).rotateX(Math.PI/2);
const uv=tile.attributes.uv;
for(let i=0;i<4;i++)uv.setXY(i,uv.getX(i)*3.05,uv.getY(i)*.8);
add(perf,tile,.25,69,25);
finishSection('IO');
// Shared impeller buffers, opposite handedness at centre.
const port=new T.Object3D();
port.name='port_12v2x6';
port.position.set(230,145.3,6.6).applyMatrix4(basis).multiplyScalar(.001);
scene.add(port);
function rotor(reverse=false){
  const items=[];
  function point(t,v,h=0){
    const radius=17+34.6*t-1.12*t**12*(2*v-1)**8;
    const u=reverse?1-v:v;
    const a=(reverse?-1:1)*(-.28*t+.86*t*t+u*(.99-.39*t));
    return new T.Vector3(radius*Math.cos(a),radius*Math.sin(a),1+u*(14-3*t)+10*u*(1-u)+1.4*t+h);
  }
  const pos=[],idx=[],N=21,M=13,row=M+1,layer=(N+1)*row;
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
  }
  for(const p of items)p.deleteAttribute('uv');
  return mergeGeometries(items);
}
const impeller=rotor().rotateX(Math.PI/2).rotateY(-Math.PI/2).scale(.001,.001,.001);
const counter=rotor(true).rotateX(Math.PI/2).rotateY(-Math.PI/2).scale(.001,.001,.001);
const eye=[[[0,10],[5,6],[7,3],[2,5]],[[6,10],[12,8],[24,21],[30,24],[40,26],[30,20],[12,6],[14,0],[10,4]],[[15,5],[26,13],[38,20],[44,22],[42,19],[30,13],[19,6],[26,4],[32,4],[37,11],[35,11],[27,8],[42,17],[39,10],[34,3],[30,1],[24,2]]];
// Turned fan rims. Profiles are ordered from the inner wall to the outer
// return, with a continuous bevel instead of a torus at the intake.
function turned(material,x,rear,profile,segments=64){
  const g=new T.LatheGeometry(profile.slice().reverse().map(([r,h])=>new T.Vector2(r,h)),segments);
  g.rotateX(rear?-Math.PI/2:Math.PI/2);
  add(material,g,x,cy,rear?13:55);
}
function badge(x,y,z,scale,side,m){
  for(const poly of eye){
    const glyph=new T.ShapeGeometry(shape(poly.map(([u,v])=>[(u-22)*scale,(v-13)*scale])));
    if(side==='rear')glyph.rotateX(Math.PI);
    if(side==='edge')glyph.rotateX(-Math.PI/2);
    add(m,glyph,x,y,z);
  }
}
badge(158,77,-3.22,.25,'rear',metal);
badge(21,149.3,60,.4,'edge',white);
badge(108,131.5,61.84,.13,'front',label);
for(const [i,x] of [...centers,293].entries()){
  finishSection(i ? 'Fan-'+i : 'Emblems');
  const rear=i===3,sign=rear?-1:1,z=rear?13:55;
  const fan=new T.Mesh(i===1?counter:impeller,blade);
  fan.name='Astral-Impeller-'+i;
  fan.position.set(x,cy,z).applyMatrix4(basis).multiplyScalar(.001);
  if(rear)fan.rotation.z=Math.PI;
  scene.add(fan);
  addRotorDetails(groups, basis, fan, () => {
    disk(blade,x,cy,z+sign*7.8,18,15.5,48);
    disk(shell,x,cy,z+sign*15.7,17.15,.4,64);
    turned(metal,x,rear,[[16.1,15.91],[16.1,16.02],[16.55,16.02],[16.55,15.91]],56);
    turned(white,x,rear,[[17,15.55],[17.15,16],[17.62,16],[17.95,15.55]],56);
    badge(x,cy,z+sign*16.08,.655,rear?'rear':'front',white);
  });
  turned(rim,x,rear,[[52,1],[52,14.72],[52.3,15.15],[53.2,15.15],[53.38,14.87],[53.38,1],[52,1]]);
  turned(i>=2?satin:shell,x,rear,[[53.65,0],[53.65,15.5],[54.1,16.06],[54.7,16.14],[56.48,15.1],[56.48,0],[53.65,0]]);
  if(i>=2){
    const trim=new T.RingGeometry(54.22,58.14,90,1,-2.28,4.56);
    if(rear)trim.rotateX(Math.PI);
    add(white,trim,x,cy,z+sign*16.19);
    const serial='25·01·37·0·R012·26·57·0';
    for(let j=0;j<serial.length;j++){
      const a=2.21-j*.184;
      const digit=new T.ShapeGeometry(font.generateShapes(serial[j],1.44),1);
      digit.rotateZ(a-Math.PI/2);
      if(rear)digit.rotateX(Math.PI);
      add(label,digit,x+55.27*Math.cos(a),cy+sign*55.27*Math.sin(a),z+sign*16.24);
    }
  }
}
finishSection('Fan-4');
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
assert(mm.every((v,i)=>Math.abs(v-[H,76,L][i])<=1));
checkGpuBounds(bounds, gpu);
assert(tris<=gpu.budgets.maxTris && data.byteLength<=1500000);
fs.writeFileSync('public/models/ROG-Astral-RTX-5090-OC.glb',new Uint8Array(data));
