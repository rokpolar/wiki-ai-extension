import * as THREE from 'three';

/**
 * AIO models put their hose ports on different sides: the datum contract fixes the coldplate and the screw
 * face, not the yaw around them. These helpers read the side off the port markers, so that one orientation
 * setting means one direction in the case, whatever the model and however the board is turned.
 */

/** Offsets below this say nothing about a side (mm-scale asymmetry of a centred outlet). */
const MIN_OFFSET_M = 0.004;
const SNAP_COS = Math.cos(THREE.MathUtils.degToRad(22.5));

type PortKind = 'block' | 'rad';
const PORT_PATTERN: Record<PortKind, RegExp> = {
  block: /^(port_tube|aio_port_block)_[12]$/i,
  rad: /^(port|aio_port)_rad_[12]$/i,
};

interface HosePorts {
  /** Mean port position relative to the body centre, flattened onto XZ. */
  offset: THREE.Vector3;
  /** Mean exit direction on XZ. Zero when unknown: an unrotated marker states no direction. */
  exit: THREE.Vector3;
  bodySize: THREE.Vector3;
}

/** The part's ports in its own space, so neither its current yaw nor its socket matters. */
function readHosePorts(part: THREE.Object3D, kind: PortKind): HosePorts | null {
  part.updateWorldMatrix(true, true);
  const inverse = part.matrixWorld.clone().invert();
  const local = new THREE.Matrix4();
  const body = new THREE.Box3();
  const box = new THREE.Box3();
  const mean = new THREE.Vector3();
  const exit = new THREE.Vector3();
  const rotation = new THREE.Quaternion();
  let count = 0;
  part.traverse((node) => {
    local.multiplyMatrices(inverse, node.matrixWorld);
    if (node instanceof THREE.Mesh) {
      if (!node.geometry.boundingBox) node.geometry.computeBoundingBox();
      body.union(box.copy(node.geometry.boundingBox!).applyMatrix4(local));
    }
    if (!PORT_PATTERN[kind].test(node.name)) return;
    count++;
    mean.add(new THREE.Vector3().setFromMatrixPosition(local));
    rotation.setFromRotationMatrix(local);
    if (Math.abs(rotation.w) < 0.999999) exit.add(new THREE.Vector3(0, 0, 1).applyQuaternion(rotation));
  });
  if (!count) return null;
  const offset = mean.divideScalar(count);
  if (!body.isEmpty()) offset.sub(body.getCenter(new THREE.Vector3()));
  return {
    offset: offset.setY(0),
    exit: exit.divideScalar(count).setY(0),
    bodySize: body.isEmpty() ? new THREE.Vector3() : body.getSize(new THREE.Vector3()),
  };
}

/** Nearest of ±X / ±Z. */
function nearestCardinal(v: THREE.Vector3): THREE.Vector3 {
  return Math.abs(v.x) > Math.abs(v.z)
    ? new THREE.Vector3(Math.sign(v.x), 0, 0)
    : new THREE.Vector3(0, 0, Math.sign(v.z) || 1);
}

/** Rotation around +Y that turns `from` into `to` (both on XZ). */
function yawBetween(from: THREE.Vector3, to: THREE.Vector3): number {
  return Math.atan2(to.x, to.z) - Math.atan2(from.x, from.z);
}

/**
 * Side of a waterblock its hoses leave from, in the part's space. `null` when no side is preferred
 * (no ports, or outlets centred on top).
 */
export function detectAioBlockHoseLocalDir(part: THREE.Object3D): THREE.Vector3 | null {
  const ports = readHosePorts(part, 'block');
  if (!ports) return null;
  const { offset, exit } = ports;
  const offCentre = offset.length() >= MIN_OFFSET_M;
  if (offCentre) {
    const side = nearestCardinal(offset);
    if (offset.clone().normalize().dot(side) >= SNAP_COS) return side;
  }
  // Outlets near a corner: the way they point tells the side.
  if (exit.length() > 0.5) return nearestCardinal(exit);
  return offCentre ? nearestCardinal(offset) : null;
}

/**
 * Yaw (around the cooler socket's +Y) that points the hoses of any block the same way in the case:
 * 0° is down, and the angle turns them counter-clockwise as seen from the open side of the board.
 */
export function computeAioBlockUnifiedYawRad(
  part: THREE.Object3D,
  anchor: THREE.Object3D,
  orientationDeg: number,
): number {
  const chosen = THREE.MathUtils.degToRad(orientationDeg);
  const hose = detectAioBlockHoseLocalDir(part);
  if (!hose) return chosen;
  const down = new THREE.Vector3(0, -1, 0)
    .applyQuaternion(anchor.getWorldQuaternion(new THREE.Quaternion()).invert())
    .setY(0);
  // On a horizontal board no side is down.
  const target = down.length() > 0.5 ? nearestCardinal(down) : new THREE.Vector3(-1, 0, 0);
  return yawBetween(hose, target) + chosen;
}

/** End of a radiator that carries the hose ports, in the part's space. `null` when the ports do not tell. */
export function detectAioRadiatorTankLocalDir(part: THREE.Object3D): THREE.Vector3 | null {
  const ports = readHosePorts(part, 'rad');
  if (!ports) return null;
  const { offset, bodySize } = ports;
  // The tanks close the long axis; a square 120 / 140 mm body leaves only the ports to go by.
  const alongX = bodySize.x > bodySize.z * 1.15;
  const alongZ = bodySize.z > bodySize.x * 1.15;
  if (alongX) offset.z = 0;
  else if (alongZ) offset.x = 0;
  if (offset.length() >= MIN_OFFSET_M) return nearestCardinal(offset);
  // Ports halfway along: either end will do, but the length must still follow the bay.
  return alongX ? new THREE.Vector3(1, 0, 0) : null;
}

/** Turns a seated radiator so that its hose end lies at the socket's +Z, as the rad datum expects. */
export function alignAioRadiatorTank(part: THREE.Object3D): void {
  const tank = detectAioRadiatorTankLocalDir(part);
  if (tank && tank.z < 0.5) part.rotateY(yawBetween(tank, new THREE.Vector3(0, 0, 1)));
}
