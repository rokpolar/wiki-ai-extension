import assert from 'node:assert/strict';
import fs from 'node:fs';
import {Box3,Vector3} from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {MeshoptDecoder} from 'three/addons/libs/meshopt_decoder.module.js';
const rules=JSON.parse(fs.readFileSync('backend/data/asset_compat_rules.json'));
for(const stem of ['Atmos240-Black-Block','Atmos240-Black-Rad','Atmos240-White-Block','Atmos240-White-Rad','NH-D12L-chromax-black']){
 const bytes=new Uint8Array(fs.readFileSync('public/models/'+stem+'.glb'));
 const {scene}=await new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).parseAsync(bytes.buffer,'');
 const bounds=new Box3().setFromObject(scene,true);
 const size=bounds.getSize(new Vector3()).multiplyScalar(1000).toArray();
 const rad=stem.endsWith('Rad'),block=stem.endsWith('Block');
 const dims=rad?[120,52.2,277]:block?[84.9,53.15,81]:[125,145,113];
 let tris=0;
 scene.traverse(o=>{
   assert(o.scale.toArray().every(n=>n>0));
   assert(!/Braided hose|Tube clip/i.test(o.name));
   if(!o.isMesh)return;
   tris+=(o.geometry.index?.count??o.geometry.attributes.position.count)/3;
   assert(rules.standardMaterialPrefixes.some(p=>o.material.name.startsWith(p)),o.material.name);
   assert(o.material.roughness>=.04);
 });
 const nodes=rad?['port_rad_1','port_rad_2']:rules.categories[block?'aio':'cooler'].requiredNodes;
 for(const key of nodes){
   const port=scene.getObjectByName(key);
   assert(port&&!port.isMesh&&bounds.clone().expandByScalar(.001).containsPoint(port.getWorldPosition(new Vector3())));
 }
 console.log(stem,size.map(x=>x.toFixed(3)),tris,bytes.length,nodes);
 assert(Math.abs(bounds.min.y)<.001&&size.every((x,i)=>Math.abs(x-dims[i])<1));
 assert(tris<=90000&&bytes.length<=1000000);
}
