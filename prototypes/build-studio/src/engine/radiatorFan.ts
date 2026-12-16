import * as T from 'three';

// Inverted sandwich trays have a shallow board end and a deeper PSU end.
// Replace the removable rear SickleFlow assembly, including its four screws.
// Never resize the radiator, fittings, or the stock fan at the other end.
export function fitRadiatorFan(part: T.Object3D, depthMm?: number) {
  if (depthMm !== 12 || !part.getObjectByName('SickleFlow_frame')) return;
  part.updateWorldMatrix(true, true);
  const inverse = part.matrixWorld.clone().invert();
  const rear: T.Object3D[] = [];
  part.traverse(node => {
    // A pooled instance may already have had its blades grouped for animation.
    if (node.userData.isRotorPivot && node.position.z < 0) rear.push(node);
    if (!(node instanceof T.Mesh) || node.parent?.userData.isRotorPivot) return;
    if (!node.geometry.boundingBox) node.geometry.computeBoundingBox();
    const box = node.geometry.boundingBox.clone().applyMatrix4(inverse.clone().multiply(node.matrixWorld));
    if (box.min.y > .0271 && box.max.z <= .00001) rear.push(node);
  });
  if (!rear.length) return;
  const material = (part.getObjectByName('SickleFlow_frame') as T.Mesh).material;
  const blade = (part.getObjectByName('Opal_blade') as T.Mesh).material;
  rear.forEach(node => node.removeFromParent());

  const frame = new T.Group();
  frame.name = 'Slim_120x12';
  frame.userData.replacementFan = true;
  frame.position.set(0, .0332, -.06);
  part.add(frame);
  const outline = new T.Shape();
  outline.moveTo(-.06,-.06);
  outline.lineTo(.06,-.06);
  outline.lineTo(.06,.06);
  outline.lineTo(-.06,.06);
  outline.closePath();
  outline.holes.push(new T.Path().absarc(0,0,.056,0,2*Math.PI,true));
  for (const x of [-.0525,.0525]) for (const z of [-.0525,.0525]) {
    outline.holes.push(new T.Path().absarc(x,z,.002,0,2*Math.PI,true));
  }
  const housing = new T.ExtrudeGeometry(outline,{ depth: .012, bevelEnabled: false, curveSegments: 32 });
  frame.add(new T.Mesh(housing.translate(0,0,-.006).rotateX(Math.PI/2),material));
  const rotor = new T.Group();
  rotor.name = 'fan_rotor';
  rotor.add(new T.Mesh(new T.CylinderGeometry(.017,.017,.009,36),material));
  frame.add(rotor);
  for (let i=0; i<4; i++) {
    const spoke = new T.BoxGeometry(.056,.001,.003).translate(.028,-.005,0).rotateY(i*Math.PI/2);
    frame.add(new T.Mesh(spoke, material));
  }
  const sweep = new T.Shape();
  sweep.moveTo(.014,-.004);
  sweep.quadraticCurveTo(.038,-.012,.054,.002);
  sweep.lineTo(.051,.018);
  sweep.quadraticCurveTo(.035,.005,.014,.006);
  const vane = new T.ExtrudeGeometry(sweep,{depth:.0008,bevelEnabled:false}).rotateX(1.24);
  for (let i=0; i<9; i++) {
    const mesh = new T.Mesh(vane,blade);
    mesh.rotation.y = i*2*Math.PI/9;
    rotor.add(mesh);
  }
}
