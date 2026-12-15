import * as THREE from 'three';

export const POWER_CLICK_SLOP_PX = 5;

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
    emissiveIntensity: 2.5,
    roughness: 0.18,
    metalness: 0.04,
    toneMapped: false,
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

function pickFrontBezelHost(caseRoot: THREE.Object3D, caseBox: THREE.Box3): THREE.Object3D {
  let best: THREE.Object3D = caseRoot;
  let bestScore = Infinity;
  const box = new THREE.Box3();
  for (const child of caseRoot.children) {
    if (child.userData?.isPowerButton || child.name === 'case_rgb_accents') continue;
    box.setFromObject(child);
    if (box.isEmpty()) continue;
    const score = Math.abs(box.max.z - caseBox.max.z);
    if (score < bestScore) {
      bestScore = score;
      best = child;
    }
  }
  return best;
}

function placeOnFrontFace(button: THREE.Object3D, host: THREE.Object3D, caseBox: THREE.Box3): void {
  const size = caseBox.getSize(new THREE.Vector3());
  const world = new THREE.Vector3(
    THREE.MathUtils.clamp(
      caseBox.max.x - Math.max(0.016, size.x * 0.16),
      caseBox.min.x + 0.01,
      caseBox.max.x - 0.008,
    ),
    THREE.MathUtils.clamp(
      caseBox.min.y + Math.max(0.016, size.y * 0.2),
      caseBox.min.y + 0.01,
      caseBox.max.y - 0.01,
    ),
    caseBox.max.z - 0.0007,
  );
  host.updateWorldMatrix(true, false);
  host.worldToLocal(world);
  button.position.copy(world);
  const worldQuat = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), Math.PI / 2);
  const parentQuat = host.getWorldQuaternion(new THREE.Quaternion());
  button.quaternion.copy(parentQuat.invert().multiply(worldQuat));
}

/**
 * Reuses an authored `case_power_button` when the case GLB has one.
 * Otherwise seats a recessed CNC button on the front bezel, inset into the shell.
 * Returns the fallback group when one was created.
 */
export function discoverOrAttachPowerButton(caseRoot: THREE.Object3D, caseBox: THREE.Box3): THREE.Group | null {
  const existing = findPowerButtons(caseRoot);
  if (existing.length > 0) {
    for (const node of existing) node.userData.isPowerButton = true;
    return null;
  }
  if (caseBox.isEmpty()) return null;
  const button = createFallbackPowerButton();
  const host = pickFrontBezelHost(caseRoot, caseBox);
  placeOnFrontFace(button, host, caseBox);
  host.add(button);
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
    material.emissiveIntensity = lit ? 2.5 * powerFactor * boost : 0;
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
