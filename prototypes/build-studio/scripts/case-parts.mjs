import * as T from 'three';
import { mergeGeometries, mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
const pi = Math.PI;
const rect = (w, h, r = 0) => {
  const s = new T.Shape(),
    a = w / 2,
    b = h / 2;
  s.moveTo(-a + r, -b);
  s.lineTo(a - r, -b);
  s.quadraticCurveTo(a, -b, a, -b + r);
  s.lineTo(a, b - r);
  s.quadraticCurveTo(a, b, a - r, b);
  s.lineTo(-a + r, b);
  s.quadraticCurveTo(-a, b, -a, b - r);
  s.lineTo(-a, -b + r);
  s.quadraticCurveTo(-a, -b, -a + r, -b);
  return s;
};
function hole(shape, x, y, w, h, r = 0.4) {
  const p = rect(w, h, r)
    .getPoints(4)
    .map((v) => v.add(new T.Vector2(x, y)));
  shape.holes.push(new T.Path(p));
}
function plate(shape, depth, bevel = 0) {
  return new T.ExtrudeGeometry(shape, {
    depth: depth - 2 * bevel,
    curveSegments: 5,
    bevelEnabled: !!bevel,
    bevelSegments: 2,
    bevelSize: bevel,
    bevelThickness: bevel,
  }).translate(0, 0, bevel - depth / 2);
}
export { rect, hole, plate };
export function caseParts(...textured) {
  const batches = new Map();
  function add(g, m, geo, x, y, z, name = '') {
    const key = g.name + '_' + m.name + '_' + name;
    if (!batches.has(key)) batches.set(key, { g, m, name, geos: [] });
    geo.translate(x, y, z);
    if (!textured.includes(m)) geo.deleteAttribute('uv');
    batches.get(key).geos.push(geo.index ? geo.toNonIndexed() : geo);
  }
  function box(g, m, x, y, z, w, h, d, r = 0) {
    add(g, m, r ? new RoundedBoxGeometry(w, h, d, 2, r) : new T.BoxGeometry(w, h, d), x, y, z);
  }
  function drum(g, m, x, y, z, r, h, axis = 'z', name = '') {
    const geo = new T.CylinderGeometry(r, r, h, 24);
    if (axis === 'x') geo.rotateZ(pi / 2);
    if (axis === 'z') geo.rotateX(pi / 2);
    add(g, m, geo, x, y, z, name);
  }
  function wire(g, m, points, r) {
    const path = new T.CatmullRomCurve3(points.map((p) => new T.Vector3(...p)));
    add(g, m, new T.TubeGeometry(path, 32, r, 8), 0, 0, 0);
  }
  function finish() {
    for (const { g, m, name, geos } of batches.values()) {
      const geo = mergeVertices(mergeGeometries(geos), 0.00001);
      geo.computeBoundingBox();
      const center = geo.boundingBox.getCenter(new T.Vector3());
      geo.translate(-center.x, -center.y, -center.z);
      const obj = new T.Mesh(geo, m);
      obj.position.copy(center);
      obj.name = name || g.name + '_' + m.name;
      g.add(obj);
    }
  }
  return { add, box, drum, wire, finish };
}
