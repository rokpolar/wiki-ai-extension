import * as THREE from 'three';
import { boxPart, mergeParts } from './cableConnectors';
import { caseLocalGeometryBounds } from './cableRouter3D';
import { DESK_CENTER_Z_M, DESK_DEPTH_M, DESK_WIDTH_M } from '../rendering/studioRooms';
import type { CaseId, StudioPresetId } from '../domain/types';

/**
 * Cables behind the PC on the desk presets: the AC cord and the display cable. They leave the rear panel, sag onto the
 * desktop and go down the grommet (dark gaming desk) or over the rear edge into the cable shelf (daylight desk).
 *
 * Everything is in desk coordinates: metres, origin on the desktop surface, +Z toward the user.
 */

const AC_RADIUS = .0036;
const VIDEO_RADIUS = .0029;
const TOUCH = .0004;
const DESK_REAR = DESK_CENTER_Z_M - DESK_DEPTH_M / 2;

/** Grommets of `buildDarkGamingDesk`. */
const GROMMET = { radius: .021, z: -.454, pcX: .58, monitorX: -.22 };
/** Folded shelf under the daylight desk: usable x range, floor and rear lip. */
const SHELF = { x: .4, floor: -.132, lipTop: -.094, z: -.424 };

/** Mated display ports in desk space, facing -Z. */
const MONITOR_PORT: Partial<Record<StudioPresetId, THREE.Vector3Tuple>> = {
  'dark-gaming': [-.07, .183, -.245],
  'daylight-desk': [-.196, .161, -.2455],
};

/** What the cables have to clear besides the PC. The desk itself is handled through its openings. */
const DESK_SOLIDS: Partial<Record<StudioPresetId, readonly THREE.Vector3Tuple[][]>> = {
  'dark-gaming': [
    // Lift column, base, screen shell with its port surround
    [[-.026, .007, -.352], [.026, .463, -.313]], [[-.133, 0, -.371], [.133, .009, -.129]], [[-.36, .14, -.245], [.36, .556, -.218]],
    // Tray floor and lips
    [[-.73, -.1445, -.492], [.73, -.1395, -.352]], [[-.73, -.1415, -.4945], [.73, -.0465, -.4895]],
    [[-.73, -.142, -.3545], [.73, -.1, -.3495]],
    // Power strip
    [[.02, -.139, -.451], [.34, -.111, -.393]],
  ],
  'daylight-desk': [
    [[-.0935, .007, -.2855], [.0535, .32, -.2765]], [[-.119, 0, -.334], [.079, .0075, -.146]], [[-.34, .127, -.2455], [.3, .505, -.231]],
    [[-.42, -.1355, -.4765], [.42, -.1315, -.3695]], [[-.42, -.1355, -.4765], [.42, -.0935, -.4725]],
    [[-.42, -.1355, -.3735], [.42, -.0935, -.3695]], [[-.777, -.069, -.398], [.777, -.032, -.361]],
    [[.776, -.73, -.436], [.824, -.031, -.384]],
    // Shelf hangers and the wall
    [[.357, -.133, -.472], [.363, -.031, -.395]], [[-.363, -.133, -.472], [-.357, -.031, -.395]],
    [[-2.7, -.74, -.68], [2.7, 2.06, -.64]],
  ],
};

export interface ExternalCableInput {
  preset: StudioPresetId;
  caseId?: CaseId;
  caseRoot: THREE.Object3D;
  /** Desk frame (the studio room root): its origin is the desktop centre line. */
  deskRoot: THREE.Object3D;
  caseParts: readonly THREE.Object3D[];
  psu?: THREE.Object3D;
  gpu?: THREE.Object3D;
}

export interface ExternalRoute {
  name: 'external_ac_cord' | 'external_display_cable';
  radius: number;
  /** One curve per visible run; the display cable of the dark desk surfaces again at the monitor grommet. */
  runs: THREE.Curve<THREE.Vector3>[];
}

/** Inlets the chassis models carry without a usable name: centre in case coordinates (x, y). */
const AC_INLET_MM: Partial<Record<CaseId, readonly [number, number]>> = { 'ncase-m2-round': [-48, 245.5] };

interface Outlet {
  position: THREE.Vector3;
  /** Draw the C14 socket too: the case has none of its own here. */
  bezel: boolean;
}

/**
 * Rear-facing AC inlet: the chassis pass-through, or the supply's own face when it closes the rear panel. Without a
 * power supply there is nothing to plug in, not even into an inlet the chassis brings along.
 */
export function findAcInlet(input: ExternalCableInput): Outlet | null {
  if (!input.psu) return null;
  const toDesk = deskMatrix(input);
  const shell = shellBounds(input, toDesk);
  if (shell.isEmpty()) return null;
  let inlet: THREE.Box3 | undefined;
  const authored = input.caseId && AC_INLET_MM[input.caseId];
  if (authored) {
    const position = v(authored[0] / 1000, authored[1] / 1000, 0).applyMatrix4(toDesk.clone().multiply(input.caseRoot.matrixWorld));
    return { position: position.setZ(shell.min.z), bezel: false };
  }
  for (const part of input.caseParts) part.traverse(node => {
    if (inlet || !/inlet|인렛|iec[ _-]?(?:surround|sleeve|recess)|c14[ _-]?socket/i.test(`${node.name} ${String(node.userData.label ?? '')}`)) return;
    const box = caseLocalGeometryBounds(node, toDesk);
    const size = box.getSize(new THREE.Vector3());
    if (!box.isEmpty() && box.min.z < shell.min.z + .025 && size.x < .08 && size.y < .08) inlet = box;
  });
  if (inlet) {
    const center = inlet.getCenter(new THREE.Vector3());
    return { position: center.setZ(inlet.min.z), bezel: false };
  }
  input.psu.updateWorldMatrix(true, false);
  const frame = toDesk.clone().multiply(input.psu.matrixWorld);
  const face = new THREE.Vector3().setFromMatrixPosition(frame);
  // Supply datum: origin on the inlet face, body along +Z.
  if (new THREE.Vector3(0, 0, 1).transformDirection(frame).z > .99 && face.z < shell.min.z + .03) {
    let socket: THREE.Box3 | undefined;
    input.psu.traverse(node => {
      if (!socket && /inlet|iec|c14/i.test(node.name)) {
        const box = caseLocalGeometryBounds(node, toDesk);
        if (!box.isEmpty() && box.getSize(new THREE.Vector3()).x < .08) socket = box;
      }
    });
    if (socket) socket.getCenter(face);
    return { position: face.setZ(Math.min(shell.min.z, socket?.min.z ?? face.z)), bezel: !socket };
  }
  // The supply sits inside with an extension lead: put its socket low on the rear panel.
  const center = shell.getCenter(new THREE.Vector3());
  return { position: new THREE.Vector3(center.x, Math.max(.045, shell.min.y + .045), shell.min.z), bezel: true };
}

/** Lowest display output of a card whose bracket faces the rear of the case. */
export function findDisplayOutput(input: ExternalCableInput): THREE.Vector3 | null {
  if (!input.gpu) return null;
  input.gpu.updateWorldMatrix(true, false);
  const frame = deskMatrix(input).multiply(input.gpu.matrixWorld);
  // Datum v2 card: bracket at local -Z, outputs in a row along local X.
  if (new THREE.Vector3(0, 0, -1).transformDirection(frame).z > -.99) return null;
  const output = new THREE.Vector3(-.045, -.009, -.087).applyMatrix4(frame);
  const shell = shellBounds(input, deskMatrix(input));
  return output.z < shell.min.z + .05 ? output.setZ(Math.min(output.z, shell.min.z)) : null;
}

function deskMatrix({ caseRoot, deskRoot }: ExternalCableInput): THREE.Matrix4 {
  caseRoot.updateWorldMatrix(true, true);
  deskRoot.updateWorldMatrix(true, false);
  return deskRoot.matrixWorld.clone().invert();
}

const boundsCache = new WeakMap<ExternalCableInput, THREE.Box3>();
function shellBounds(input: ExternalCableInput, toDesk: THREE.Matrix4): THREE.Box3 {
  let box = boundsCache.get(input);
  if (!box) {
    box = new THREE.Box3();
    for (const part of input.caseParts) box.union(caseLocalGeometryBounds(part, toDesk));
    boundsCache.set(input, box);
  }
  return box;
}

const v = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);

/** How far a cord stands off the rear panel, and how early it swings over to its opening. */
interface Hang { reach: number; sway: number }
const LOOSE: Hang = { reach: 1, sway: 1 };
const HANGS: readonly Hang[] = [1, .6, 1.5].flatMap(reach => [1, .45, 1.5].map(sway => ({ reach, sway })));

/** Hangs from a rear-facing plug and settles on the desktop, heading for `(x, z)`. */
function drapeToDesk(from: THREE.Vector3, x: number, z: number, radius: number, { reach, sway }: Hang = LOOSE): THREE.Vector3[] {
  const rest = radius + TOUCH;
  const room = Math.max(.012, from.z - z);
  const out = Math.min(.03 * reach, room * .45);
  const swing = (t: number) => THREE.MathUtils.lerp(from.x, x, Math.min(.95, t * sway));
  const points = [from, v(from.x, from.y - .001, from.z - out * .4)];
  if (from.y > .05) {
    points.push(v(swing(.06), from.y - Math.min(.03, from.y * .3), from.z - out));
    if (from.y > .14) points.push(v(swing(.3), from.y * .45, from.z - out * 1.25));
    points.push(v(swing(.55), Math.min(.034, from.y * .4), from.z - out * 1.15));
  }
  if (room > .09) points.push(v(swing(.82), rest, THREE.MathUtils.lerp(from.z, z, .62)));
  return points;
}

/** Down through a grommet into the tray. */
const intoGrommet = (x: number, radius: number) => [
  v(x, radius + .012, GROMMET.z + .004), v(x, -.004, GROMMET.z), v(x, -.05, GROMMET.z), v(x, -.085, GROMMET.z - .002),
];

/** Over the rear edge in a loose arch, sideways behind the desk and across the lip into the shelf. */
function intoShelf(x: number, radius: number, shelfX: number, outer = false): THREE.Vector3[] {
  const bend = .014;
  const arch = [0, 30, 60, 90].map(deg => {
    const a = THREE.MathUtils.degToRad(deg);
    return v(x, radius + .003 - bend + bend * Math.cos(a), DESK_REAR + .004 - bend * Math.sin(a));
  });
  // The cord coming from further out runs behind and below its neighbour, so the two never cross.
  const behind = DESK_REAR - (outer ? .024 : .012);
  const drop = outer ? .012 : 0;
  return [
    v(x, radius + TOUCH, DESK_REAR + .034), ...arch,
    v(THREE.MathUtils.lerp(x, shelfX, .3), -.046 - drop, behind), v(THREE.MathUtils.lerp(x, shelfX, .8), -.068 - drop, behind + .002),
    v(shelfX, SHELF.lipTop + radius + .014, -.474), v(shelfX - .03, SHELF.lipTop + .002, -.445),
    v(shelfX - .07, SHELF.floor + radius + .001, SHELF.z),
  ];
}

/** Smooth curve through the points, kept on top of the desktop wherever it lies on it. */
function settle(points: readonly THREE.Vector3[], radius: number, open: (p: THREE.Vector3) => boolean): THREE.CatmullRomCurve3 {
  const curve = new THREE.CatmullRomCurve3(points.map(p => p.clone()), false, 'centripetal');
  const samples = curve.getSpacedPoints(Math.max(12, Math.ceil(curve.getLength() / .006)));
  for (const p of samples) if (p.y > -.006 && p.y < radius + TOUCH && !open(p)) p.y = radius + TOUCH;
  return new THREE.CatmullRomCurve3(samples, false, 'centripetal');
}

/** Whether a run stays clear of the desk, its fittings, the monitor, the PC and the other cable. */
export function externalRunFits(
  run: THREE.Curve<THREE.Vector3>, radius: number, preset: StudioPresetId, shell: THREE.Box3,
  others: readonly { run: THREE.Curve<THREE.Vector3>; radius: number }[] = [],
): boolean {
  const solids = (DESK_SOLIDS[preset] ?? []).map(([min, max]) => new THREE.Box3(v(...min), v(...max)));
  const slab = new THREE.Box3(v(-DESK_WIDTH_M / 2, -.036, DESK_REAR), v(DESK_WIDTH_M / 2, 0, DESK_REAR + DESK_DEPTH_M));
  const crossings = others.map(o => ({ radius: o.radius, points: o.run.getSpacedPoints(Math.ceil(o.run.getLength() / .003)) }));
  return run.getSpacedPoints(Math.ceil(run.getLength() / .0015)).every(p => {
    const inGrommet = preset === 'dark-gaming' && [GROMMET.pcX, GROMMET.monitorX]
      .some(x => Math.hypot(p.x - x, p.z - GROMMET.z) + radius <= GROMMET.radius);
    return (inGrommet || slab.distanceToPoint(p) >= radius)
      && shell.distanceToPoint(p) >= radius
      && solids.every(box => box.distanceToPoint(p) >= radius)
      && crossings.every(o => o.points.every(q => p.distanceTo(q) >= radius + o.radius));
  });
}

/** Moulded plug pointing at +Z, mating face at the origin, cable leaving toward -Z. */
function acPlug(): THREE.BufferGeometry {
  // IEC C13: chamfered face, boot, ribbed strain relief
  const outline = new THREE.Shape([[-.0135, -.0095], [.0135, -.0095], [.0135, .004], [.0085, .0095], [-.0085, .0095], [-.0135, .004]]
    .map(([x, y]) => new THREE.Vector2(x, y)));
  const body = new THREE.ExtrudeGeometry(outline, { depth: .019, bevelEnabled: true, bevelSize: .0008, bevelThickness: .0008, bevelSegments: 2 })
    .translate(0, 0, -.0205);
  return mergeParts([body, ...strainRelief(.0068, AC_RADIUS, -.0205, 5)]);
}

function videoPlug(): THREE.BufferGeometry {
  return mergeParts([
    boxPart(.0205, .0088, .022, 0, 0, -.0115), boxPart(.017, .0102, .012, 0, 0, -.0135),
    ...strainRelief(.0046, VIDEO_RADIUS, -.0225, 4),
  ]);
}

function strainRelief(radius: number, wire: number, z: number, ribs: number): THREE.BufferGeometry[] {
  return Array.from({ length: ribs }, (_, i) => {
    const r = THREE.MathUtils.lerp(radius, wire + .0004, i / (ribs - 1));
    return new THREE.CylinderGeometry(r, r * .94, .0014, 14).rotateX(Math.PI / 2).translate(0, 0, z - .0007 - i * .0019);
  });
}

/** C14 panel socket frame around the plug. */
function inletBezel(): THREE.BufferGeometry {
  return mergeParts([
    boxPart(.048, .0045, .002, 0, .0133, -.001), boxPart(.048, .0045, .002, 0, -.0133, -.001),
    boxPart(.0085, .0222, .002, -.01975, 0, -.001), boxPart(.0085, .0222, .002, .01975, 0, -.001),
  ]);
}

const PLUG_LENGTH = .032;

/** Shifts a cord sideways when it would run right on top of its neighbour. */
const clearOf = (x: number, neighbour: number | undefined, side: number) =>
  neighbour !== undefined && Math.abs(x - neighbour) < .02 ? neighbour + side * .02 : x;

/** Builds the desk cables, merged to at most three meshes. Returns null when the preset has no desk or nothing fits. */
export function buildExternalDeskCables(input: ExternalCableInput): THREE.Group | null {
  const { preset } = input;
  const port = MONITOR_PORT[preset];
  if (!port) return null;
  const shell = shellBounds(input, deskMatrix(input));
  if (shell.isEmpty()) return null;
  const dark = preset === 'dark-gaming';
  const open = (p: THREE.Vector3) => dark
    ? [GROMMET.pcX, GROMMET.monitorX].some(x => Math.hypot(p.x - x, p.z - GROMMET.z) < GROMMET.radius)
    : p.z < DESK_REAR + .002;
  const routes: ExternalRoute[] = [];
  const jackets: THREE.BufferGeometry[] = [];
  const plugs: THREE.BufferGeometry[] = [];
  const metal: THREE.BufferGeometry[] = [];

  const placed: { run: THREE.Curve<THREE.Vector3>; radius: number }[] = [];
  /** Tries the hanging variants of each run in turn; the cable is only drawn when all its runs are clear. */
  const add = (name: ExternalRoute['name'], radius: number, paths: ((hang: Hang) => THREE.Vector3[])[]): boolean => {
    const runs: THREE.Curve<THREE.Vector3>[] = [];
    for (const path of paths) {
      const run = HANGS.map(hang => settle(path(hang), radius, open))
        .find(candidate => externalRunFits(candidate, radius, preset, shell, placed));
      if (!run) return false;
      runs.push(run);
    }
    placed.push(...runs.map(run => ({ run, radius })));
    routes.push({ name, radius, runs });
    for (const run of runs) jackets.push(new THREE.TubeGeometry(run, Math.ceil(run.getLength() / .004), radius, 12, false));
    return true;
  };
  const tail = (p: THREE.Vector3) => v(p.x, p.y, p.z - PLUG_LENGTH);

  const inlet = findAcInlet(input);
  if (inlet) {
    const start = tail(inlet.position);
    const side = (findDisplayOutput(input)?.x ?? -Infinity) > start.x ? -1 : 1;
    // Keep the two cords from crossing: each takes its own half of the opening.
    const x = dark ? GROMMET.pcX + side * .0095 : THREE.MathUtils.clamp(start.x, -.7, .74);
    const path = (hang: Hang) => dark
      ? [...drapeToDesk(start, x, GROMMET.z, AC_RADIUS, hang), ...intoGrommet(x, AC_RADIUS)]
      : [...drapeToDesk(start, x, DESK_REAR + .034, AC_RADIUS, hang), ...intoShelf(x, AC_RADIUS, side > 0 ? .24 : .32, side > 0)];
    if (add('external_ac_cord', AC_RADIUS, [path])) {
      plugs.push(acPlug().translate(...inlet.position.toArray()));
      if (inlet.bezel) plugs.push(inletBezel().translate(...inlet.position.toArray()));
    }
  }

  const output = findDisplayOutput(input);
  if (output) {
    const start = tail(output);
    const monitor = v(...port);
    const end = tail(monitor);
    const side = inlet && inlet.position.x > output.x ? -1 : 1;
    const x = dark ? GROMMET.pcX + side * .0095 : THREE.MathUtils.clamp(clearOf(start.x, inlet?.position.x, side), -.7, .74);
    const edge = DESK_REAR + .034;
    const paths = dark ? [
      (hang: Hang) => [...drapeToDesk(start, x, GROMMET.z, VIDEO_RADIUS, hang), ...intoGrommet(x, VIDEO_RADIUS)],
      (hang: Hang) => [...drapeToDesk(end, GROMMET.monitorX, GROMMET.z, VIDEO_RADIUS, hang), ...intoGrommet(GROMMET.monitorX, VIDEO_RADIUS)],
    ] : [
      (hang: Hang) => [...drapeToDesk(start, x, edge, VIDEO_RADIUS, hang), ...intoShelf(x, VIDEO_RADIUS, side > 0 ? .24 : .32, side > 0)],
      (hang: Hang) => [...drapeToDesk(end, monitor.x, edge, VIDEO_RADIUS, hang), ...intoShelf(monitor.x, VIDEO_RADIUS, monitor.x + .03)],
    ];
    if (add('external_display_cable', VIDEO_RADIUS, paths)) {
      for (const p of [output, monitor]) {
        plugs.push(videoPlug().translate(...p.toArray()));
        metal.push(boxPart(.0165, .0052, .001, p.x, p.y, p.z - .0002));
      }
    }
  }
  if (!routes.length) return null;

  const root = new THREE.Group();
  root.name = 'external_desk_cables';
  root.userData.routes = routes;
  const mesh = (name: string, parts: THREE.BufferGeometry[], material: THREE.MeshStandardMaterialParameters) => {
    if (!parts.length) return;
    const result = new THREE.Mesh(mergeParts(parts), new THREE.MeshStandardMaterial(material));
    result.name = name;
    result.castShadow = result.receiveShadow = true;
    root.add(result);
  };
  mesh('external_jackets', jackets, { color: '#15171b', roughness: .7 });
  mesh('external_plugs', plugs, { color: '#1b1e23', roughness: .52 });
  mesh('external_shells', metal, { color: '#9aa0a8', metalness: .85, roughness: .34 });
  return root;
}
