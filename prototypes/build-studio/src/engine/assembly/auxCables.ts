import * as THREE from 'three';
import { boxPart, mergeParts } from './cableConnectors';
import {
  caseLocalGeometryBounds, renderedRouteFits, routeCableAvoidingObstacles,
  type CableObstacle, type CablePort, type CableRoute, type PowerCableSceneContext,
} from './cableRouter3D';
import type { CableMaterials } from './cableStyles';
import { fanZoneOfSocket } from './fanSlotLayout';
import { RAD_SOCKET_PREFIX } from './matingSystem';
import { computeParallelRibbonFrames } from './powerCables';

/**
 * Thin internal leads for the `full` density: 4-wire fan / pump leads and the front-panel harness.
 * Each lead is optional. One that cannot reach its header without touching something is left out.
 */

const WIRE_RADIUS = .00042;
const WIRE_PITCH = .00092;
/** Swept radius of the flat 4-wire lead. */
const LEAD_RADIUS = WIRE_PITCH * 1.5 + WIRE_RADIUS + .00012;
const PLUG = { width: .0106, height: .0056, depth: .0078 };
const PCB_TOP = .0021;
/** Pin header under a plug. */
const HEADER_HEIGHT = .0085;
/** How strongly leads prefer the chassis edges. */
const TUCK = 1.6;

export interface AuxCableInput {
  context: PowerCableSceneContext;
  /** Everything mounted, by socket. */
  mounted: ReadonlyMap<string, THREE.Object3D>;
  caseParts?: readonly THREE.Object3D[];
  obstacles: readonly CableObstacle[];
  previous: readonly CableRoute[];
}

export interface AuxCables {
  group: THREE.Group;
  /** Leads that were wanted but had no clear path. */
  omitted: string[];
}

const VOXEL = .004;

/** Chassis surfaces inside the envelope, as runs of 4 mm voxels: part bounding boxes would fill the whole case. */
export function chassisObstacles(context: PowerCableSceneContext, parts: readonly THREE.Object3D[]): CableObstacle[] {
  const bounds = context.caseBox;
  const size = bounds.getSize(new THREE.Vector3());
  const [nx, ny, nz] = [size.x, size.y, size.z].map(d => Math.max(1, Math.ceil(d / VOXEL)));
  if (!(nx * ny * nz < 8_000_000)) return [];
  const filled = new Uint8Array(nx * ny * nz);
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  const matrix = new THREE.Matrix4();
  const triangle = new THREE.Triangle();
  const corners = [triangle.a, triangle.b, triangle.c];
  const box = new THREE.Box3();
  const cell = new THREE.Box3();
  const low = new THREE.Vector3();
  const high = new THREE.Vector3();
  const visit = (node: THREE.Object3D) => {
    node.children.forEach(visit);
    if (!(node instanceof THREE.Mesh)) return;
    matrix.multiplyMatrices(inverse, node.matrixWorld);
    const { index, attributes: { position } } = node.geometry;
    if (!node.geometry.boundingBox) node.geometry.computeBoundingBox();
    if (!box.copy(node.geometry.boundingBox).applyMatrix4(matrix).intersectsBox(bounds)) return;
    const count = index?.count ?? position.count;
    for (let i = 0; i + 2 < count; i += 3) {
      corners.forEach((p, j) => p.fromBufferAttribute(position as THREE.BufferAttribute, index?.getX(i + j) ?? i + j).applyMatrix4(matrix));
      box.setFromPoints(corners);
      if (!box.intersectsBox(bounds)) continue;
      low.copy(box.min).max(bounds.min).sub(bounds.min).divideScalar(VOXEL).floor();
      high.copy(box.max).min(bounds.max).sub(bounds.min).divideScalar(VOXEL).floor();
      const single = low.equals(high);
      for (let z = low.z; z <= Math.min(high.z, nz - 1); z++) for (let y = low.y; y <= Math.min(high.y, ny - 1); y++) {
        for (let x = low.x; x <= Math.min(high.x, nx - 1); x++) {
          const at = (z * ny + y) * nx + x;
          if (filled[at]) continue;
          if (!single) {
            cell.min.set(x, y, z).multiplyScalar(VOXEL).add(bounds.min);
            cell.max.copy(cell.min).addScalar(VOXEL);
            if (!cell.intersectsTriangle(triangle)) continue;
          }
          filled[at] = 1;
        }
      }
    }
  };
  parts.forEach(visit);
  const result: CableObstacle[] = [];
  for (let z = 0; z < nz; z++) for (let y = 0; y < ny; y++) for (let x = 0; x < nx; x++) {
    if (!filled[(z * ny + y) * nx + x]) continue;
    const from = x;
    while (x + 1 < nx && filled[(z * ny + y) * nx + x + 1]) x++;
    const min = new THREE.Vector3(from, y, z).multiplyScalar(VOXEL).add(bounds.min);
    const max = new THREE.Vector3(x + 1, y + 1, z + 1).multiplyScalar(VOXEL).add(bounds.min);
    result.push({ key: 'chassis', box: new THREE.Box3(min, max) });
  }
  return result;
}

interface HeaderSeat { port: CablePort; matrix: THREE.Matrix4 }

const GRID = .002;
interface HeightMap { cols: number; rows: number; min: THREE.Vector2; max: THREE.Vector2; height: Float32Array }
const heightMaps = new WeakMap<THREE.BufferGeometry, HeightMap>();

/** Tallest component above each 2 mm cell of the board, in datum v2 board space. */
function boardHeightMap(board: THREE.Object3D): HeightMap | undefined {
  let key: THREE.BufferGeometry | undefined;
  board.traverse(node => { if (!key && node instanceof THREE.Mesh) key = node.geometry; });
  if (!key) return undefined;
  const cached = heightMaps.get(key);
  if (cached) return cached;
  board.updateWorldMatrix(true, true);
  const inverse = board.matrixWorld.clone().invert();
  const bounds = caseLocalGeometryBounds(board, inverse);
  const min = new THREE.Vector2(bounds.min.x, bounds.min.z);
  const max = new THREE.Vector2(bounds.max.x, bounds.max.z);
  const cols = Math.ceil((max.x - min.x) / GRID) + 1;
  const rows = Math.ceil((max.y - min.y) / GRID) + 1;
  if (!(cols * rows < 200_000)) return undefined;
  const height = new Float32Array(cols * rows).fill(-Infinity);
  const v = [0, 1, 2].map(() => new THREE.Vector3());
  board.traverse(node => {
    if (!(node instanceof THREE.Mesh)) return;
    const matrix = inverse.clone().multiply(node.matrixWorld);
    const { index, attributes: { position } } = node.geometry;
    const count = index?.count ?? position.count;
    for (let i = 0; i + 2 < count; i += 3) {
      v.forEach((p, j) => node.getVertexPosition(index?.getX(i + j) ?? i + j, p).applyMatrix4(matrix));
      const top = Math.max(v[0].y, v[1].y, v[2].y);
      const c1 = Math.floor((Math.max(v[0].x, v[1].x, v[2].x) - min.x) / GRID);
      const r1 = Math.floor((Math.max(v[0].z, v[1].z, v[2].z) - min.y) / GRID);
      for (let r = Math.floor((Math.min(v[0].z, v[1].z, v[2].z) - min.y) / GRID); r <= r1; r++) {
        for (let c = Math.floor((Math.min(v[0].x, v[1].x, v[2].x) - min.x) / GRID); c <= c1; c++) {
          height[r * cols + c] = Math.max(height[r * cols + c], top);
        }
      }
    }
  });
  const map = { cols, rows, min, max, height };
  heightMaps.set(key, map);
  return map;
}

/** Free header positions nearest to `want` (board-space x, z), with open air above them. */
function headerSeats(
  context: PowerCableSceneContext, map: HeightMap, want: THREE.Vector2, alongX: boolean, obstacles: readonly CableObstacle[],
): HeaderSeat[] {
  const board = context.mountedHardware.get('mobo')!;
  const frame = context.caseRoot.matrixWorld.clone().invert().multiply(board.matrixWorld);
  const half = new THREE.Vector2(PLUG.width / 2 + .0006, PLUG.height / 2 + .0006);
  if (!alongX) half.set(half.y, half.x);
  const spots: { x: number; z: number; d: number }[] = [];
  for (let x = map.min.x + half.x + .012; x < map.max.x - half.x - .001; x += GRID) {
    for (let z = map.min.y + half.y + .001; z < map.max.y - half.y - .001; z += GRID) {
      const d = Math.hypot(x - want.x, z - want.y);
      if (d < .07) spots.push({ x, z, d });
    }
  }
  spots.sort((a, b) => a.d - b.d);
  const result: HeaderSeat[] = [];
  const box = new THREE.Box3();
  for (const { x, z } of spots) {
    let clear = true;
    for (let r = Math.floor((z - half.y - map.min.y) / GRID); clear && r <= Math.floor((z + half.y - map.min.y) / GRID); r++) {
      for (let c = Math.floor((x - half.x - map.min.x) / GRID); c <= Math.floor((x + half.x - map.min.x) / GRID); c++) {
        // The PCB itself must be there, and nothing taller than small SMD parts.
        const h = map.height[r * map.cols + c];
        if (!(h > 0 && h < PCB_TOP + .0014)) { clear = false; break; }
      }
    }
    if (!clear) continue;
    box.set(new THREE.Vector3(x - half.x, PCB_TOP + .0016, z - half.y),
      new THREE.Vector3(x + half.x, PCB_TOP + HEADER_HEIGHT + PLUG.depth + .003, z + half.y)).applyMatrix4(frame);
    if (!context.caseBox.containsBox(box) || obstacles.some(o => o.key !== 'mobo' && o.box.intersectsBox(box))) continue;
    if (result.some(s => s.port.position.distanceTo(box.getCenter(new THREE.Vector3())) < .012)) continue;
    const axisX = new THREE.Vector3(alongX ? 1 : 0, 0, alongX ? 0 : 1);
    const up = new THREE.Vector3(0, 1, 0);
    const matrix = frame.clone().multiply(new THREE.Matrix4().makeBasis(axisX, up.clone().cross(axisX), up).setPosition(x, PCB_TOP, z));
    result.push({
      matrix,
      port: {
        host: 'mobo',
        position: new THREE.Vector3(x, PCB_TOP + HEADER_HEIGHT + PLUG.depth, z).applyMatrix4(frame),
        normal: up.transformDirection(frame),
        widthAxis: axisX.transformDirection(frame),
      },
    });
    if (result.length === 4) break;
  }
  return result;
}

/** Shrouded header with the lead's keyed plug pushed on. Local Z rises from the PCB. */
function headerPlug(): THREE.BufferGeometry {
  const { width: w, height: h, depth: d } = PLUG;
  return mergeParts([
    boxPart(w * .96, h * .9, HEADER_HEIGHT * .32, 0, 0, HEADER_HEIGHT * .16),
    boxPart(w * .5, .0008, HEADER_HEIGHT, 0, h / 2 - .0004, HEADER_HEIGHT / 2),
    boxPart(w, h - .001, d * .86 + HEADER_HEIGHT * .66, 0, -.0005, HEADER_HEIGHT * .34 + (d * .86 + HEADER_HEIGHT * .66) / 2),
    boxPart(w * .18, .001, d * .8, -w * .24, h / 2 - .0005, HEADER_HEIGHT + d * .45),
    boxPart(w * .18, .001, d * .8, w * .24, h / 2 - .0005, HEADER_HEIGHT + d * .45),
  ]);
}

/** Flat ribbon of parallel wires along a routed centre line. */
function wireRibbon(route: CableRoute, across: THREE.Vector3, wires: number): THREE.BufferGeometry {
  const samples = Math.max(16, Math.ceil(route.curve.getLength() / .0022));
  const frames = computeParallelRibbonFrames(route.curve, samples, across);
  return mergeParts(Array.from({ length: wires }, (_, i) => new THREE.TubeGeometry(
    new THREE.CatmullRomCurve3(frames.map(f => f.pos.clone().addScaledVector(f.widthAxis, (i - (wires - 1) / 2) * WIRE_PITCH)), false, 'centripetal'),
    samples, WIRE_RADIUS, 5, false)));
}

interface LeadSource { name: string; ports: CablePort[] }

/** Lead exits around a fan frame (or pump head): the middle and corners of its four side faces. */
function frameExits(context: PowerCableSceneContext, host: string, object: THREE.Object3D, toward: THREE.Vector3): CablePort[] {
  object.updateWorldMatrix(true, true);
  const box = caseLocalGeometryBounds(object, object.matrixWorld.clone().invert());
  if (box.isEmpty()) return [];
  const frame = context.caseRoot.matrixWorld.clone().invert().multiply(object.matrixWorld);
  const center = box.getCenter(new THREE.Vector3());
  const half = box.getSize(new THREE.Vector3()).multiplyScalar(.5);
  const ports: CablePort[] = [];
  // Fans and pump heads both sit on their mounting face, with local +Y as the thickness.
  for (const [axis, along] of [['x', 'z'], ['z', 'x']] as const) {
    for (const sign of [-1, 1]) for (const slide of [-.72, 0, .72]) {
      const position = center.clone();
      position[axis] += sign * (half[axis] + LEAD_RADIUS + .0004);
      position[along] += slide * half[along];
      const normal = new THREE.Vector3();
      normal[axis] = sign;
      ports.push({
        host,
        position: position.applyMatrix4(frame),
        normal: normal.transformDirection(frame),
        widthAxis: new THREE.Vector3(0, 1, 0).transformDirection(frame),
      });
    }
  }
  return ports.filter(p => context.caseBox.containsPoint(p.position))
    .sort((a, b) => a.position.distanceTo(toward) - b.position.distanceTo(toward)).slice(0, 5);
}

/** Probe the sides of an air cooler's fan frame. The thin axis may be horizontal
 * (tower cooler) or vertical (down-draft). Never start on a rotor or heatsink fin. */
function coolerFanExits(context: PowerCableSceneContext, cooler: THREE.Object3D, host: string, goal: THREE.Vector3) {
  const ports: CablePort[] = [];
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  const ray = new THREE.Raycaster();
  cooler.traverse(node => {
    if (!/frame|fan[ _-]?housing/i.test(String(node.userData.name ?? node.name))) return;
    const box = caseLocalGeometryBounds(node, inverse);
    const size = box.getSize(new THREE.Vector3());
    const [thin, u, v] = (['x', 'y', 'z'] as const).slice().sort((a, b) => size[a] - size[b]);
    if (size[thin] < .008 || size[thin] > .04 || size[u] < .06 || size[v] > .16 || size[u] < size[v] * .82) return;
    const widthAxis = new THREE.Vector3();
    widthAxis[thin] = 1;
    for (const [out, side] of [[u, v], [v, u]]) {
      for (const sign of [-1, 1]) for (const fraction of [-.16, .16, 0]) {
        const position = box.getCenter(new THREE.Vector3());
        position[out] += sign * (.5 * size[out] + .004);
        position[side] += fraction * size[side];
        const normal = new THREE.Vector3();
        normal[out] = sign;
        ray.set(position.clone().applyMatrix4(context.caseRoot.matrixWorld),
          normal.clone().negate().transformDirection(context.caseRoot.matrixWorld));
        const hit = ray.intersectObject(node, true)[0];
        if (!hit) continue;
        const surface = hit.point.applyMatrix4(inverse);
        if (surface.distanceTo(position) > .007 || !context.caseBox.containsPoint(surface)) continue;
        ports.push({ host, position: surface, normal, widthAxis });
      }
    }
  });
  const sorted = ports.sort((a, b) => a.position.distanceTo(goal) - b.position.distanceTo(goal));
  return sorted.filter((p, i) => sorted.findIndex(q => q.normal.equals(p.normal)) === i);
}

/** Middle of the front button / I/O cluster, just inside the panel it sits in. */
function frontPanelPorts(
  context: PowerCableSceneContext, parts: readonly THREE.Object3D[], pattern: RegExp, obstacles: readonly CableObstacle[],
): CablePort[] {
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  let position: THREE.Vector3 | undefined;
  for (const part of parts) {
    part.traverse(node => {
      if (position || !(pattern.test(node.name) || pattern.test(String(node.userData.label ?? '')))) return;
      const box = caseLocalGeometryBounds(node, inverse);
      if (!box.isEmpty() && box.getSize(new THREE.Vector3()).length() < .06) position = box.getCenter(new THREE.Vector3());
    });
  }
  if (!position) return [];
  const { min, max } = context.caseBox;
  // The control sits in whichever panel is nearest; its harness starts behind that panel.
  let best = { axis: 'z' as 'x' | 'y' | 'z', sign: -1, gap: Infinity };
  for (const axis of ['x', 'y', 'z'] as const) {
    for (const [gap, sign] of [[max[axis] - position[axis], -1], [position[axis] - min[axis], 1]]) {
      if (gap < best.gap) best = { axis, sign, gap };
    }
  }
  const inset = LEAD_RADIUS + .0012;
  position.clamp(min.clone().addScalar(inset), max.clone().subScalar(inset));
  const normal = new THREE.Vector3();
  normal[best.axis] = best.sign;
  const widthAxis = best.axis === 'x' ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(1, 0, 0);
  // Step in past the panel's own thickness and brackets to where the harness is loose, nearest spots first.
  const [u, v] = (['x', 'y', 'z'] as const).filter(axis => axis !== best.axis);
  const found: { d: number; p: THREE.Vector3 }[] = [];
  for (let depth = 0; depth <= .044; depth += .004) for (let du = -.024; du <= .0241; du += .008) for (let dv = -.024; dv <= .0241; dv += .008) {
    const p = position.clone().addScaledVector(normal, depth);
    p[u] += du;
    p[v] += dv;
    if (p.distanceTo(p.clone().clamp(min.clone().addScalar(inset), max.clone().subScalar(inset))) > 1e-9) continue;
    const ahead = p.clone().addScaledVector(normal, .008);
    if (obstacles.some(o => o.box.distanceToPoint(p) < inset || o.box.distanceToPoint(ahead) < inset)) continue;
    found.push({ d: depth + Math.hypot(du, dv), p });
  }
  return found.sort((a, b) => a.d - b.d).filter((_, i) => i % 5 === 0).slice(0, 3)
    .map(({ p }) => ({ host: 'front_io', position: p, normal, widthAxis }));
}

export function buildAuxCables(input: AuxCableInput, materials: CableMaterials): AuxCables {
  const { context, mounted, caseParts = [] } = input;
  const root = new THREE.Group();
  root.name = 'aux_cables_root';
  const omitted: string[] = [];
  const board = context.mountedHardware.get('mobo');
  const map = board && boardHeightMap(board);
  if (!board || !map) return { group: root, omitted };
  context.caseRoot.updateWorldMatrix(true, true);
  // These leads run along the chassis, so the chassis itself has to be avoided too.
  const obstacles = [...input.obstacles, ...chassisObstacles(context, caseParts)];
  const previous = [...input.previous];
  const hostOf = (object: THREE.Object3D) => {
    for (const [key, value] of context.mountedHardware) if (value === object) return key;
    return 'aux';
  };

  const lay = (name: string, starts: CablePort[], ends: (HeaderSeat | CablePort)[], wires = 4): boolean => {
    // Trying every pairing is wasted work once the first few near ones are blocked.
    let tries = 0;
    for (const end of ends) for (const start of starts.slice(0, 3)) {
      if (tries++ >= 6) { omitted.push(name); return false; }
      const seat = 'port' in end ? end : undefined;
      const target = 'port' in end ? end.port : end;
      const route = routeCableAvoidingObstacles([start, target], context.caseBox, obstacles, LEAD_RADIUS, previous,
        .007, false, undefined, undefined, false, undefined, TUCK);
      if (!route) continue;
      const group = new THREE.Group();
      group.name = name;
      const cable = new THREE.Mesh(wireRibbon(route, start.widthAxis!, wires), materials.lead);
      cable.name = 'aux_wires';
      group.add(cable);
      let plug: THREE.Mesh | undefined;
      if (seat) {
        plug = new THREE.Mesh(headerPlug().applyMatrix4(seat.matrix), materials.plastic);
        plug.name = 'aux_header_plug';
        group.add(plug);
      }
      // The header stands on the PCB inside the board's own boxes, so its seat was checked against the height map.
      const foreign = obstacles.filter(o => o.key !== 'mobo');
      const fits = renderedRouteFits(cable, route, context.caseBox, obstacles, previous)
        && (!plug || renderedRouteFits(plug, route, context.caseBox, foreign, previous));
      if (!fits) {
        group.children.forEach(child => (child as THREE.Mesh).geometry.dispose());
        continue;
      }
      group.children.forEach(child => { child.castShadow = child.receiveShadow = true; });
      group.userData.route = route;
      group.userData.inferredExit = true;
      previous.push(route);
      if (plug) obstacles.push({ key: name, box: new THREE.Box3().setFromObject(plug) });
      root.add(group);
      return true;
    }
    omitted.push(name);
    return false;
  };

  const [width, depth] = [map.max.x, map.max.y];
  const boardFrame = context.caseRoot.matrixWorld.clone().invert().multiply(board.matrixWorld);
  const boardPoint = (x: number, z: number) => new THREE.Vector3(x, .012, z).applyMatrix4(boardFrame);
  const seats = (x: number, z: number, alongX: boolean) => headerSeats(context, map, new THREE.Vector2(x, z), alongX, obstacles);
  // Usual header spots: CPU_FAN on the top edge right of the socket, SYS_FAN further along the front edge.
  const cpuFan: [number, number] = [Math.min(.13, width * .74), .006];
  const sysFan: [number, number] = [width - .012, depth * .72];

  // Pump head first: its header is the most contested.
  const aio = [...mounted].some(([socket]) => socket.startsWith(RAD_SOCKET_PREFIX));
  const cooler = [...mounted].find(([socket]) => socket.startsWith('socket_cooler_'))?.[1];
  if (aio && cooler) {
    lay('aux_pump_lead', frameExits(context, hostOf(cooler), cooler, boardPoint(...cpuFan)), seats(...cpuFan, true));
  }

  if (!aio && cooler) {
    const exits = coolerFanExits(context, cooler, hostOf(cooler), boardPoint(...cpuFan));
    if (exits.length) lay('aux_cpu_fan', exits, [...seats(...cpuFan, true), ...seats(...cpuFan, false)]);
  }

  const zones = new Map<string, THREE.Object3D[]>();
  for (const [socket, object] of [...mounted].sort(([a], [b]) => a.localeCompare(b, 'en', { numeric: true }))) {
    const zone = socket.startsWith(RAD_SOCKET_PREFIX) ? 'radiator' : fanZoneOfSocket(socket);
    if (zone) zones.set(zone, [...(zones.get(zone) ?? []), object]);
  }
  for (const [zone, fans] of zones) {
    // Chain the fans of a zone and run a single lead from the one nearest the header.
    const goal = boardPoint(...(zone === 'radiator' ? cpuFan : sysFan));
    const at = (o: THREE.Object3D) => o.getWorldPosition(new THREE.Vector3()).applyMatrix4(context.caseRoot.matrixWorld.clone().invert());
    const chain = fans.slice().sort((a, b) => at(a).distanceTo(goal) - at(b).distanceTo(goal));
    const sources: LeadSource[] = chain.map((fan, i) => ({
      name: `aux_fan_${zone}_${i + 1}`,
      ports: frameExits(context, hostOf(fan), fan, i ? at(chain[i - 1]) : goal),
    }));
    if (!lay(sources[0].name, sources[0].ports, seats(...(zone === 'radiator' ? cpuFan : sysFan), zone === 'radiator'))) continue;
    for (let i = 1; i < sources.length; i++) {
      // Jump between matching faces so the link runs along the same chassis edge.
      const links = sources[i].ports.map(p => ({
        from: p, to: frameExits(context, hostOf(chain[i - 1]), chain[i - 1], p.position)
          .filter(q => q.normal.dot(p.normal) > .9 || q.normal.dot(p.normal) < -.9),
      })).filter(l => l.to.length);
      if (!links.length || !lay(sources[i].name, [links[0].from], links[0].to)) break;
    }
  }

  const wanted: [string, RegExp, HeaderSeat[]][] = [
    ['aux_front_panel', /power.?button|전원.?(?:키|버튼|스위치)|_power$/i,
      // Boards with a card over the bottom edge carry the front-panel pins on the front edge.
      [...seats(width - .012, depth - .008, true).slice(0, 2), ...seats(width - .008, depth * .75, false).slice(0, 2)]],
    ['aux_front_usb_c', /usb.?c/i, seats(width - .008, depth * .5, false)],
  ];
  for (const [name, pattern, ends] of wanted) {
    const starts = frontPanelPorts(context, caseParts, pattern, obstacles);
    if (starts.length) lay(name, starts, ends);
  }
  return { group: root, omitted };
}
