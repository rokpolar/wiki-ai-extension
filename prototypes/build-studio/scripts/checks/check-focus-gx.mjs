import assert from 'node:assert/strict';
import fs from 'node:fs';
import {Box3,Vector3} from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {MeshoptDecoder} from 'three/addons/libs/meshopt_decoder.module.js';
const rules=JSON.parse(fs.readFileSync('backend/data/asset_compat_rules.json'));
for(const stem of [750,850,1000].map(w=>'Seasonic-Focus-GX-'+w)){
 const bytes=new Uint8Array(fs.readFileSync('public/models/'+stem+'.glb'));
 const {scene}=await new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).parseAsync(bytes.buffer,'');
 const bounds=new Box3().setFromObject(scene,true);
 const size=bounds.getSize(new Vector3()).multiplyScalar(1000).toArray();
 const dims=[150,86,140];
 let tris=0;
 scene.traverse(o=>{
   assert(o.scale.toArray().every(n=>n>0));
   if(!o.isMesh)return;
   tris+=(o.geometry.index?.count??o.geometry.attributes.position.count)/3;
   assert(rules.standardMaterialPrefixes.some(p=>o.material.name.startsWith(p)),o.material.name);
   assert(o.material.roughness>=.04);
 });
 const nodes=[...rules.categories.psu.requiredNodes,'port_atx24','port_gpu_pwr'];
 for(const key of nodes){
   const port=scene.getObjectByName(key);
   assert(port&&!port.isMesh&&bounds.clone().expandByScalar(.001).containsPoint(port.getWorldPosition(new Vector3())));
   if(key==='port_atx24'||key==='port_gpu_pwr'){
     const expected=new Vector3(key==='port_atx24'?-.034:.049,-.018,.14);
     assert(port.getWorldPosition(new Vector3()).distanceTo(expected)<.001,key);
   }
 }
 console.log(stem,size.map(x=>x.toFixed(3)),tris,bytes.length,nodes);
 assert(Math.abs(bounds.min.z)<.001&&size.every((x,i)=>Math.abs(x-dims[i])<1));
 assert(tris<=90000&&bytes.length<=1000000);
}
