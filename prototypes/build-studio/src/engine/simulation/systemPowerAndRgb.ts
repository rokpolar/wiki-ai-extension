import * as THREE from 'three';

export const POWER_CLICK_SLOP_PX = 5;

/** Scene-linear HDR peak: tone mapping keeps the ring white and the bloom pass gives it a small halo. */
export const POWER_LED_INTENSITY = 3.4;

export function isStationaryClick(dx: number, dy: number, slop = POWER_CLICK_SLOP_PX): boolean {
  return dx * dx + dy * dy < slop * slop;
}

export function objectIsPowerButton(object: THREE.Object3D | null): boolean {
  let cursor = object;
  while (cursor) {
    if (cursor.userData?.isPowerButton || /^case_power_button$/i.test(cursor.name)) return true;
    cursor = cursor.parent;
  }
  return false;
}

function isUnder(node: THREE.Object3D, ancestor: THREE.Object3D): boolean {
  let cursor: THREE.Object3D | null = node.parent;
  while (cursor) {
    if (cursor === ancestor) return true;
    cursor = cursor.parent;
  }
  return false;
}

export function findPowerButtons(root: THREE.Object3D): THREE.Object3D[] {
  const found: THREE.Object3D[] = [];
  root.traverse((node) => {
    if (node.userData?.isPowerButton || /^case_power_button$/i.test(node.name)) found.push(node);
  });
  return found.filter((node) => !found.some((other) => other !== node && isUnder(node, other)));
}

export function createFallbackPowerButton(): THREE.Group {
  const group = new THREE.Group();
  group.name = 'case_power_button';
  group.userData.isPowerButton = true;

  const bezelMat = new THREE.MeshStandardMaterial({ color: '#1a1e24', metalness: 0.72, roughness: 0.32 });
  const capMat = new THREE.MeshStandardMaterial({ color: '#2c333d', metalness: 0.58, roughness: 0.36 });
  const ledMat = new THREE.MeshStandardMaterial({
    name: 'SFF_LED_Fixed_Power',
    color: '#f4feff',
    emissive: '#e9fdff',
    emissiveIntensity: POWER_LED_INTENSITY,
    roughness: 0.18,
    metalness: 0.04,
  });
  ledMat.userData.isPowerLed = true;
  ledMat.userData.isFixedLed = true;

  const bezel = new THREE.Mesh(new THREE.CylinderGeometry(0.0072, 0.0075, 0.0022, 32), bezelMat);
  bezel.userData.isPowerButton = true;
  const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.0045, 0.0047, 0.00115, 28), capMat);
  cap.position.y = 0.00045;
  cap.userData.isPowerButton = true;
  const ring = new THREE.Mesh(new THREE.TorusGeometry(0.00555, 0.00065, 10, 28), ledMat);
  ring.name = 'power_led_ring';
  ring.rotation.x = Math.PI / 2;
  ring.position.y = 0.0012;
  ring.userData.isPowerButton = true;

  group.add(bezel, cap, ring);
  return group;
}

// Probe the front quarter only. A slot opening onto the rear panel is not a seat.
function frontSeat(root: THREE.Object3D, box: THREE.Box3) {
  root.updateWorldMatrix(true, true);
  const size = box.getSize(new THREE.Vector3());
  const ray = new THREE.Raycaster();
  ray.ray.direction.set(0,0,-1);
  ray.far = .01 + size.z * .25;
  const normalMatrix = new THREE.Matrix3();
  const panels = root instanceof THREE.Mesh ? [root] : root.children.filter(child =>
    !/^(socket|cable|aio_tube|airflow|mate_marker)_root$/.test(child.name));
  for (const y of [.2,.8,.5,.1,.9]) for (const x of [.84,.16,.5,.7,.3]) {
    ray.ray.origin.copy(box.min).add(new THREE.Vector3(size.x*x,size.y*y,size.z+.01));
    const hit = ray.intersectObjects(panels,true).find(h => h.face && !h.object.userData.isRgb);
    if (!hit?.face) continue;
    const normal = hit.face.normal.clone().applyNormalMatrix(normalMatrix.getNormalMatrix(hit.object.matrixWorld));
    if (normal.z < .5) continue;
    const rotation = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0,1,0),normal);
    // Reject thin edges, holes and folds crossing the bezel footprint.
    const probe = new THREE.Raycaster();
    probe.ray.direction.copy(normal).negate();
    probe.far = .01001;
    let supported = true;
    for (let i=0; i<12; i++) {
      const a = i*Math.PI/6;
      probe.ray.origin.set(.0075*Math.cos(a),.01,.0075*Math.sin(a)).applyQuaternion(rotation).add(hit.point);
      const contact = probe.intersectObject(hit.object,false)[0];
      if (!contact || Math.abs(contact.distance-.01) > .00001) {
        supported = false;
        break;
      }
    }
    if (supported) return { host: hit.object, rotation, center: hit.point.addScaledVector(normal,.0011) };
  }
  return null;
}

export function discoverOrAttachPowerButton(caseRoot: THREE.Object3D, caseBox: THREE.Box3): THREE.Group | null {
  const existing = findPowerButtons(caseRoot);
  if (existing.length > 0) {
    for (const node of existing) node.userData.isPowerButton = true;
    return null;
  }
  if (caseBox.isEmpty()) return null;
  const seat = frontSeat(caseRoot,caseBox);
  if (!seat) return null;
  const button = createFallbackPowerButton();
  button.position.copy(seat.center);
  button.quaternion.copy(seat.rotation);
  button.updateMatrixWorld();
  seat.host.attach(button);
  return button;
}

export function collectPowerLedMaterials(root: THREE.Object3D): THREE.MeshStandardMaterial[] {
  const materials: THREE.MeshStandardMaterial[] = [];
  const buttons = findPowerButtons(root);
  for (const button of buttons) {
    button.traverse((node) => {
      if (!(node instanceof THREE.Mesh)) return;
      const list = Array.isArray(node.material) ? node.material : [node.material];
      for (const material of list) {
        if (!(material instanceof THREE.MeshStandardMaterial)) continue;
        if (material.userData?.isPowerLed || material.name === 'SFF_LED_Fixed_Power' || material.name.startsWith('SFF_LED_Fixed_Power')) {
          materials.push(material);
        }
      }
    });
  }
  return materials;
}

export function applyPowerLedMaterials(
  materials: readonly THREE.MeshStandardMaterial[],
  powerFactor: number,
  hovered: boolean,
): void {
  const lit = powerFactor > 0.004;
  const boost = hovered && lit ? 1.45 : 1;
  for (const material of materials) {
    material.color.set(lit ? '#f4feff' : '#2a313a');
    material.emissive.set(lit ? '#e9fdff' : '#000000');
    material.emissiveIntensity = lit ? POWER_LED_INTENSITY * powerFactor * boost : 0;
  }
}

export class PowerButtonController {
  powerOn: boolean;
  private down: { x: number; y: number } | null = null;

  constructor(
    initialPower: boolean,
    private onToggle?: (powerOn: boolean) => void,
  ) {
    this.powerOn = initialPower;
  }

  setPower(powerOn: boolean): void {
    this.powerOn = powerOn;
  }

  pointerDown(x: number, y: number): void {
    this.down = { x, y };
  }

  pointerUp(x: number, y: number, hitPower: boolean): boolean {
    const down = this.down;
    this.down = null;
    if (!down || !hitPower || !isStationaryClick(x - down.x, y - down.y)) return false;
    this.powerOn = !this.powerOn;
    this.onToggle?.(this.powerOn);
    return true;
  }

  cancel(): void {
    this.down = null;
  }
}
