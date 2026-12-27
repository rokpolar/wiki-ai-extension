import * as THREE from 'three';
import type { FanZoneId, SocketId } from '../domain/types';
import { fanZoneOfSocket } from './fanSlotLayout';
import type { SocketFrame } from './matingSystem';

/** Radiator sizes with the number of fans side by side. */
const RADIATORS = [[240, 2], [280, 2], [360, 3], [420, 3], [120, 1], [140, 1]] as const;
/** Where a radiator goes first when several zones take it. */
const ZONES: readonly FanZoneId[] = ['top', 'side', 'front', 'bottom', 'rear'];

/** Slots this far (m) from where the next fan of a radiator belongs are part of its row. */
const ROW_TOLERANCE = 0.02;
const PLANE_TOLERANCE = 0.015;
/** Bolt patterns of larger fans sit up to this much (m) further apart. */
const PITCH_SLACK = 0.025;

export const radiatorInterface = (sizeMm: number): string => `rad.${Math.round(sizeMm)}.v1`;

/** Zone order for radiator sockets; authored names without a zone come last. */
export function radiatorZoneRank(socketId: SocketId): number {
  const rank = ZONES.findIndex((zone) => socketId.startsWith(`socket_rad_${zone}`));
  return rank < 0 ? ZONES.length : rank;
}

const accepts = (frame: SocketFrame, id: string) => frame.mountInterface === id || frame.compatibleInterfaces.includes(id);
const normalOf = (frame: SocketFrame) => new THREE.Vector3(0, 1, 0).applyQuaternion(frame.quaternion);

/** The row of `count` slots a radiator occupies: as many as possible of them declare it, the lowest numbers first. */
function findRow(slots: readonly SocketFrame[], hosts: readonly SocketFrame[], count: number, fan: number): SocketFrame[] {
  let best: SocketFrame[] = [];
  let bestHosts = 0;
  for (const first of slots) {
    for (const second of slots) {
      const step = second.position.clone().sub(first.position);
      const pitch = step.length();
      if (pitch < fan - 0.005 || pitch > fan + PITCH_SLACK) continue;
      if (Math.abs(step.dot(normalOf(first))) > PLANE_TOLERANCE) continue;
      const row = Array.from({ length: count }, (_, i) => {
        const at = first.position.clone().addScaledVector(step, i);
        return slots.find((slot) => slot.position.distanceTo(at) <= ROW_TOLERANCE);
      });
      const found = row.filter((slot) => slot !== undefined);
      const declared = found.filter((slot) => hosts.includes(slot)).length;
      if (found.length === count && declared > bestHosts) {
        best = found;
        bestHosts = declared;
      }
    }
  }
  return best.length ? best : [hosts[0]];
}

/** Rotation whose +Y is the slots' and whose +Z, the radiator's long axis, runs along the row. */
function rowRotation(row: readonly SocketFrame[]): THREE.Quaternion {
  const own = row[0].quaternion;
  if (row.length < 2) return own.clone();
  const y = normalOf(row[0]);
  const z = row[row.length - 1].position.clone().sub(row[0].position);
  z.addScaledVector(y, -z.dot(y)).normalize();
  const authored = new THREE.Vector3(0, 0, 1).applyQuaternion(own);
  if (Math.abs(authored.dot(z)) > 0.9) return own.clone();
  return new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(y.clone().cross(z), y, z));
}

/**
 * Radiator sockets for the fan slots that declare a radiator size (`rad.<size>.v1` or `rad_support_mm`) no authored
 * `socket_rad_*` takes. A radiator is centred on the slots it spans, and `coversFanSlots` lists every slot whose fan
 * would be in its way.
 */
export function deriveRadiatorFrames(frames: ReadonlyMap<SocketId, SocketFrame>): SocketFrame[] {
  const authored = [...frames.values()].filter((frame) => frame.name.startsWith('socket_rad_'));
  const derived: SocketFrame[] = [];
  for (const zone of ZONES) {
    const slots = [...frames.values()]
      .filter((frame) => fanZoneOfSocket(frame.name) === zone)
      .sort((a, b) => a.name.localeCompare(b.name, 'en', { numeric: true }));
    const inZone: SocketFrame[] = [];
    for (const [sizeMm, count] of RADIATORS) {
      const id = radiatorInterface(sizeMm);
      const hosts = slots.filter((slot) => accepts(slot, id));
      if (!hosts.length || authored.some((frame) => accepts(frame, id))) continue;
      const parallel = slots.filter((slot) => normalOf(slot).dot(normalOf(hosts[0])) > 0.96);
      const row = count > 1 ? findRow(parallel, hosts, count, sizeMm / count / 1000) : [hosts[0]];
      const position = row.reduce((sum, slot) => sum.add(slot.position), new THREE.Vector3()).divideScalar(row.length);
      const quaternion = rowRotation(row);
      const toRadiator = quaternion.clone().invert();
      const coversFanSlots = parallel.filter((slot) => {
        if (row.includes(slot)) return true;
        const { x, y, z } = slot.position.clone().sub(position).applyQuaternion(toRadiator);
        return Math.abs(y) <= PLANE_TOLERANCE
          && Math.abs(z) < (sizeMm + 120) / 2000 - 0.0005 && Math.abs(x) < 0.1195;
      }).map((slot) => slot.name);
      const same = inZone.find((frame) => frame.position.distanceTo(position) < 1e-4);
      if (same) {
        same.compatibleInterfaces = [...same.compatibleInterfaces, id];
        same.coversFanSlots = [...new Set([...same.coversFanSlots!, ...coversFanSlots])];
        continue;
      }
      const base = `socket_rad_${zone}`;
      const taken = (name: string) => frames.has(name) || inZone.some((frame) => frame.name === name);
      let name = base;
      for (let n = 2; taken(name); n++) name = `${base}_${n}`;
      inZone.push({
        name,
        mountInterface: id,
        compatibleInterfaces: [],
        coversFanSlots,
        exclusiveGroup: row[0].exclusiveGroup,
        followPartPrefix: row[0].followPartPrefix,
        spineFactor: row[0].spineFactor,
        extraTravel: row[0].extraTravel,
        position,
        quaternion,
      });
    }
    derived.push(...inZone);
  }
  return derived;
}
