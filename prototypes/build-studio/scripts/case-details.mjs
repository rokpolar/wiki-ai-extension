// Add small machined parts to normalized CAD exports without re-encoding
// their compressed surfaces. Dimensions here are in mm.
import * as T from 'three';
import { activeScene, parseGlb, serializeGlb } from './datum-lib.mjs';

export function caseDetails(input, file) {
  if (!['LP-P8.glb','T1.glb'].includes(file)) return input;
  const {json, bin} = parseGlb(input);
  const chunks = [bin];
  const lp = file === 'LP-P8.glb';
  const mm = xyz => xyz.map(n => n / 1000);
  const root = node => activeScene(json).nodes.push(json.nodes.push(node)-1);
  const finish = json.materials.push({
    name: 'SFF_Case_Fixed_Graphite',
    pbrMetallicRoughness: { baseColorFactor: [.045,.055,.065,1], metallicFactor: .72, roughnessFactor: .3 },
  })-1;
  const led = json.materials.push({
    name: 'SFF_LED_Fixed_Power', emissiveFactor: [.8,.95,1],
  })-1;
  function attribute(attr) {
    const bytes = Buffer.from(attr.array.buffer);
    const bufferView = json.bufferViews.push({
      buffer: 0, byteOffset: json.buffers[0].byteLength, byteLength: bytes.length,
    })-1;
    chunks.push(bytes);
    json.buffers[0].byteLength += bytes.length;
    const box = new T.Box3().setFromBufferAttribute(attr);
    return json.accessors.push({ bufferView, componentType: 5126, count: attr.count,
      type: 'VEC3', min: box.min.toArray(), max: box.max.toArray() })-1;
  }
  function mesh(name, geometry, material = finish) {
    const {position,normal} = geometry.scale(.001,.001,.001).toNonIndexed().attributes;
    const attributes = { POSITION: attribute(position), NORMAL: attribute(normal) };
    return json.meshes.push({name, primitives: [{attributes,material}]})-1;
  }
  const panel = json.nodes.find(n => n.name.startsWith(lp ? 'P01 ' : 'F02 '));
  const radius = lp ? 3.8 : 6;
  const ring = mesh('Power halo',new T.TorusGeometry(radius*.72,.23,8,36).translate(0,0,1.2),led);
  const cap = mesh('Power cap',new T.CylinderGeometry(radius-.3,radius,1.2,36)
    .rotateX(Math.PI/2).translate(0,0,.6));
  root({ name: 'case_power_button', translation: mm(lp ? [79,12,165] : [44,45,167.5]),
    extras: {part: 1, travel: panel.extras.travel}, mesh: cap,
    children: [json.nodes.push({name:'power_led_ring',mesh:ring})-1] });

  // +Z is the exposed normal, +X the length. The LP front is slotted,
  // so its diffuser attaches to the underside of the upper window rail.
  const host = lp ? json.nodes.find(n => n.name.startsWith('C02 ')) : panel;
  const point = mm(lp ? [-78,243,0] : [0,55,163.5]);
  const marker = {
    name:'rgb_strip_interior',
    translation: point.map((value,i) => (value-host.translation[i])/host.scale[i]),
    rotation: lp ? [.5,-.5,.5,.5] : [0,1,0,0],
  };
  (host.children ??= []).push(json.nodes.push(marker)-1);
  if (lp) {
    const window = json.nodes.find(n => n.name.startsWith('P04 '));
    const rail = mesh('Side rail',new T.BoxGeometry(7,8,282));
    for (const y of [107.5,212.5]) root({name:'P04 side rail '+y,mesh:rail,
      translation:mm([-77.5,y,12]),extras:{part:4,travel:window.extras.travel}});
  }
  return serializeGlb({json,bin:Buffer.concat(chunks)});
}
