import * as THREE from 'three';
import type { SandboxAssetCategory } from './glbValidator';

/**
 * Semi-transparent Mechanical Datum Contract v2 guides for the upload sandbox.
 * Lengths are metres (mm × 0.001). The caller must {@link disposeDatumGuide} on category change and unmount.
 */

export type PsuGuideForm = 'sfx' | 'atx' | 'both';

export interface DatumGuideOptions {
  psuForm?: PsuGuideForm;
}

/** Mini-ITX outline in the motherboard datum (rear-I/O × edge corner at the origin, +X front, +Z expansion). */
export const MINI_ITX_OUTLINE_MM = 170;
/** Rear-hole inset and 6.2in × 6.1in span. Pattern centre X ≈ 88.9mm, matching B850-I `socket_cooler_cpu` X = 88mm. */
export const MINI_ITX_HOLES_MM: readonly (readonly [number, number])[] = [
  [10.16, 7.62],
  [10.16 + 157.48, 7.62],
  [10.16, 7.62 + 154.94],
  [10.16 + 157.48, 7.62 + 154.94],
];

const MM = 0.001;

function mm(value: number): number {
  return value * MM;
}

function lineMaterial(color: string, opacity: number): THREE.LineBasicMaterial {
  return new THREE.LineBasicMaterial({ color, transparent: true, opacity, depthTest: false, toneMapped: false });
}

function dashedLoop(name: string, points: THREE.Vector3[], color: string, dash: number): THREE.LineLoop {
  const geo = new THREE.BufferGeometry().setFromPoints(points);
  const mat = new THREE.LineDashedMaterial({
    color,
    transparent: true,
    opacity: 0.9,
    dashSize: dash,
    gapSize: dash * 0.65,
    depthTest: false,
    toneMapped: false,
  });
  const line = new THREE.LineLoop(geo, mat);
  line.computeLineDistances();
  line.name = name;
  line.renderOrder = 4;
  return line;
}

function solidLoop(name: string, points: THREE.Vector3[], color: string): THREE.LineLoop {
  const line = new THREE.LineLoop(
    new THREE.BufferGeometry().setFromPoints(points),
    lineMaterial(color, 0.95),
  );
  line.name = name;
  line.renderOrder = 4;
  return line;
}

function rectXZ(widthM: number, depthM: number, y = 0.0004): THREE.Vector3[] {
  const x = widthM / 2;
  const z = depthM / 2;
  return [
    new THREE.Vector3(-x, y, -z),
    new THREE.Vector3(x, y, -z),
    new THREE.Vector3(x, y, z),
    new THREE.Vector3(-x, y, z),
  ];
}

function rectXY(widthM: number, heightM: number, z = 0): THREE.Vector3[] {
  const x = widthM / 2;
  const y = heightM / 2;
  return [
    new THREE.Vector3(-x, -y, z),
    new THREE.Vector3(x, -y, z),
    new THREE.Vector3(x, y, z),
    new THREE.Vector3(-x, y, z),
  ];
}

function addHole(parent: THREE.Object3D, name: string, x: number, y: number, z: number, flat: 'y' | 'z'): void {
  const mesh = new THREE.Mesh(
    new THREE.RingGeometry(mm(1.15), mm(1.7), 18),
    new THREE.MeshBasicMaterial({
      color: '#f8fafc',
      transparent: true,
      opacity: 0.9,
      side: THREE.DoubleSide,
      depthTest: false,
      toneMapped: false,
    }),
  );
  mesh.name = name;
  mesh.position.set(x, y, z);
  mesh.rotation.x = flat === 'y' ? -Math.PI / 2 : 0;
  mesh.renderOrder = 5;
  parent.add(mesh);
}

function addArrow(parent: THREE.Object3D, name: string, dir: THREE.Vector3, length: number, color: string): void {
  const group = new THREE.Group();
  group.name = name;
  const n = dir.clone().normalize();
  const mat = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.95, depthTest: false, toneMapped: false });
  const shaft = new THREE.Mesh(new THREE.CylinderGeometry(mm(0.7), mm(0.7), length * 0.72, 8), mat);
  const head = new THREE.Mesh(new THREE.ConeGeometry(mm(2.4), length * 0.28, 10), mat);
  const align = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), n);
  shaft.quaternion.copy(align);
  head.quaternion.copy(align);
  shaft.position.copy(n).multiplyScalar(length * 0.36);
  head.position.copy(n).multiplyScalar(length * 0.86);
  group.add(shaft, head);
  parent.add(group);
}

function addAxis(parent: THREE.Object3D): void {
  const gizmo = new THREE.Group();
  gizmo.name = 'axis_gizmo';
  const span = mm(70);
  const segs: Array<[string, number, number, number, string]> = [
    ['axis_x', span, 0, 0, '#ff3b30'],
    ['axis_y', 0, span, 0, '#34c759'],
    ['axis_z', 0, 0, span, '#0a84ff'],
    ['axis_nx', -span * 0.72, 0, 0, '#ffd60a'],
  ];
  for (const [name, x, y, z, color] of segs) {
    const geo = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(0, 0, 0),
      new THREE.Vector3(x, y, z),
    ]);
    const line = new THREE.Line(geo, lineMaterial(color, 1));
    line.name = name;
    line.renderOrder = 6;
    gizmo.add(line);
  }
  parent.add(gizmo);
}

function addGrid(parent: THREE.Object3D, plane: 'xz' | 'xy'): void {
  const extent = mm(200);
  const step = mm(10);
  const minor: number[] = [];
  const major: number[] = [];
  const count = Math.round(extent / step);
  const push = (bag: number[], ax: number, ay: number, az: number, bx: number, by: number, bz: number) => {
    bag.push(ax, ay, az, bx, by, bz);
  };
  for (let i = -count; i <= count; i += 1) {
    const t = i * step;
    const bag = i % 5 === 0 ? major : minor;
    if (plane === 'xz') {
      push(bag, -extent, 0, t, extent, 0, t);
      push(bag, t, 0, -extent, t, 0, extent);
    } else {
      push(bag, -extent, t, 0, extent, t, 0);
      push(bag, t, -extent, 0, t, extent, 0);
    }
  }
  const grid = new THREE.Group();
  grid.name = 'datum_grid';
  grid.userData.minorMm = 10;
  grid.userData.majorMm = 50;
  const add = (positions: number[], opacity: number) => {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    const lines = new THREE.LineSegments(geo, lineMaterial('#93c5fd', opacity));
    lines.renderOrder = 1;
    grid.add(lines);
  };
  add(minor, 0.28);
  add(major, 0.55);
  parent.add(grid);
}

function addDatumPlane(parent: THREE.Object3D, axis: 'y' | 'z'): void {
  const size = mm(400);
  const geo = new THREE.PlaneGeometry(size, size);
  if (axis === 'y') geo.rotateX(-Math.PI / 2);
  const mesh = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({
    color: axis === 'y' ? '#38bdf8' : '#f59e0b',
    transparent: true,
    opacity: 0.14,
    side: THREE.DoubleSide,
    depthWrite: false,
    toneMapped: false,
  }));
  mesh.name = 'datum_plane';
  mesh.userData.matingAxis = axis;
  mesh.renderOrder = 0;
  parent.add(mesh);
  addGrid(parent, axis === 'y' ? 'xz' : 'xy');
}

function addMobo(parent: THREE.Object3D): void {
  const y = 0.0005;
  const outline = MINI_ITX_OUTLINE_MM * MM;
  parent.add(solidLoop('itx_outline', [
    new THREE.Vector3(0, y, 0),
    new THREE.Vector3(outline, y, 0),
    new THREE.Vector3(outline, y, outline),
    new THREE.Vector3(0, y, outline),
  ], '#e2e8f0'));
  for (const [x, z] of MINI_ITX_HOLES_MM) addHole(parent, 'itx_hole', mm(x), y, mm(z), 'y');
}

function addPsu(parent: THREE.Object3D, form: PsuGuideForm): void {
  const specs = [
    { id: 'sfx', name: 'psu_sfx_outline', hole: 'psu_sfx_hole', w: 125, h: 63.5, inset: 7, color: '#67e8f9' },
    { id: 'atx', name: 'psu_atx_outline', hole: 'psu_atx_hole', w: 150, h: 86, inset: 8, color: '#fdba74' },
  ] as const;
  for (const spec of specs) {
    const group = new THREE.Group();
    group.name = spec.name;
    group.visible = form === 'both' || form === spec.id;
    group.add(dashedLoop(`${spec.name}_loop`, rectXY(mm(spec.w), mm(spec.h)), spec.color, spec.id === 'sfx' ? mm(3) : mm(5)));
    const hx = mm(spec.w / 2 - spec.inset);
    const hy = mm(spec.h / 2 - spec.inset);
    for (const x of [-hx, hx]) {
      for (const y of [-hy, hy]) addHole(group, spec.hole, x, y, 0, 'z');
    }
    parent.add(group);
  }
}

function addFan(parent: THREE.Object3D): void {
  const frames = [
    { size: 120, pitch: 105, name: 'fan_120_outline', hole: 'fan_120_screw', color: '#a5b4fc' },
    { size: 140, pitch: 124.5, name: 'fan_140_outline', hole: 'fan_140_screw', color: '#c4b5fd' },
  ];
  for (const frame of frames) {
    parent.add(solidLoop(frame.name, rectXZ(mm(frame.size), mm(frame.size), 0.0006), frame.color));
    const h = mm(frame.pitch / 2);
    for (const x of [-h, h]) {
      for (const z of [-h, h]) addHole(parent, frame.hole, x, 0.0007, z, 'y');
    }
  }
  addArrow(parent, 'airflow_arrow', new THREE.Vector3(0, 1, 0), mm(48), '#34c759');
}

function addCooler(parent: THREE.Object3D): void {
  parent.add(solidLoop('am5_ihs', rectXZ(mm(40), mm(40), 0.0005), '#e2e8f0'));
  parent.add(dashedLoop('am5_retention', rectXZ(mm(54), mm(90), 0.0005), '#f472b6', mm(2.5)));
  addArrow(parent, 'growth_arrow', new THREE.Vector3(0, 1, 0), mm(46), '#fb7185');
}

/** 240 mm class radiator (120 x 277 mm) with its two fans; other sizes keep the same origin and axes. */
function addRadiator(parent: THREE.Object3D): void {
  parent.add(solidLoop('rad_240_outline', rectXZ(mm(120), mm(277), 0.0006), '#a5b4fc'));
  const pitch = mm(105 / 2);
  for (const center of [mm(-60), mm(60)]) {
    for (const x of [-pitch, pitch]) {
      for (const z of [-pitch, pitch]) addHole(parent, 'rad_fan_screw', x, 0.0007, center + z, 'y');
    }
  }
  addArrow(parent, 'growth_arrow', new THREE.Vector3(0, 1, 0), mm(52), '#fb7185');
}

function addGpu(parent: THREE.Object3D): void {
  const finger = new THREE.Line(
    new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(0, 0, 0),
      new THREE.Vector3(0, 0, mm(89)),
    ]),
    lineMaterial('#facc15', 1),
  );
  finger.name = 'pcie_goldfinger';
  parent.add(finger);
  const bracket = new THREE.Mesh(
    new THREE.PlaneGeometry(mm(120), mm(40)),
    new THREE.MeshBasicMaterial({
      color: '#94a3b8',
      transparent: true,
      opacity: 0.28,
      side: THREE.DoubleSide,
      depthWrite: false,
      toneMapped: false,
    }),
  );
  bracket.name = 'io_bracket_plane';
  bracket.position.set(mm(-20), 0, mm(-12));
  parent.add(bracket);
  addArrow(parent, 'length_arrow', new THREE.Vector3(0, 0, 1), mm(80), '#38bdf8');
}

function addRam(parent: THREE.Object3D): void {
  const half = mm(133.35 / 2);
  const line = new THREE.Line(
    new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(-half, 0, 0),
      new THREE.Vector3(half, 0, 0),
    ]),
    lineMaterial('#f9a8d4', 1),
  );
  line.name = 'ddr5_baseline';
  line.userData.lengthMm = 133.35;
  parent.add(line);
  addArrow(parent, 'height_arrow', new THREE.Vector3(0, 1, 0), mm(44), '#f472b6');
}

function addCase(parent: THREE.Object3D): void {
  const marker = (name: string, dir: THREE.Vector3, color: string) => {
    addArrow(parent, name, dir, mm(60), color);
  };
  marker('dir_front', new THREE.Vector3(0, 0, 1), '#0a84ff');
  marker('dir_window', new THREE.Vector3(-1, 0, 0), '#ffd60a');
  marker('dir_rear', new THREE.Vector3(0, 0, -1), '#fb7185');
}

export function buildDatumGuide(category: SandboxAssetCategory, options: DatumGuideOptions = {}): THREE.Group {
  const root = new THREE.Group();
  root.name = 'v2_datum_guide';
  const matingAxis = category === 'psu' || category === 'gpu' ? 'z' : 'y';
  addDatumPlane(root, matingAxis);
  addAxis(root);
  switch (category) {
    case 'mobo':
      addMobo(root);
      break;
    case 'psu':
      addPsu(root, options.psuForm ?? 'both');
      break;
    case 'fan_top':
    case 'fan_rear':
      addFan(root);
      break;
    case 'cooler':
    case 'aio':
      addCooler(root);
      break;
    case 'aio_rad':
      addRadiator(root);
      break;
    case 'gpu':
      addGpu(root);
      break;
    case 'ram':
      addRam(root);
      break;
    case 'case':
      addCase(root);
      break;
    default:
      break;
  }
  return root;
}

export function datumGuideNodeNames(root: THREE.Object3D): string {
  const names = new Set<string>();
  root.traverse((obj) => {
    if (obj.name) names.add(obj.name);
  });
  return [...names].sort().join(' ');
}

export function disposeDatumGuide(root: THREE.Object3D): void {
  const geometries = new Set<THREE.BufferGeometry>();
  const materials = new Set<THREE.Material>();
  const textures = new Set<THREE.Texture>();
  root.traverse((obj) => {
    const drawable = obj as THREE.Mesh;
    if (drawable.geometry && obj.type !== 'Sprite') geometries.add(drawable.geometry);
    const raw = drawable.material;
    const list = raw ? (Array.isArray(raw) ? raw : [raw]) : [];
    for (const material of list) {
      materials.add(material);
      const map = (material as THREE.MeshBasicMaterial).map;
      if (map) textures.add(map);
    }
  });
  for (const geometry of geometries) geometry.dispose();
  for (const texture of textures) texture.dispose();
  for (const material of materials) material.dispose();
}

export function mountDatumPreview(
  host: HTMLElement,
  options: {
    category: SandboxAssetCategory;
    enabled: boolean;
    psuForm?: PsuGuideForm;
    modelRoot?: THREE.Object3D | null;
  },
): () => void {
  const guide = buildDatumGuide(options.category, { psuForm: options.psuForm });
  guide.visible = options.enabled;
  host.dataset.guide = options.enabled ? 'on' : 'off';
  host.dataset.guideNodes = datumGuideNodeNames(guide);
  const scene = new THREE.Scene();
  scene.add(guide);
  const model = options.modelRoot && !options.modelRoot.parent ? options.modelRoot : null;
  if (model) scene.add(model);
  const lights: THREE.Light[] = [];
  let renderer: THREE.WebGLRenderer | null = null;
  try {
    const hemi = new THREE.HemisphereLight('#f8fafc', '#1e293b', 1.2);
    const key = new THREE.DirectionalLight('#ffffff', 1.35);
    lights.push(hemi, key);
    scene.add(hemi, key);
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setClearColor(0x000000, 0);
    const width = host.clientWidth || 320;
    const height = host.clientHeight || 220;
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.setSize(width, height, false);
    const camera = new THREE.PerspectiveCamera(38, width / Math.max(1, height), 0.001, 10);
    const box = new THREE.Box3().setFromObject(scene);
    const center = box.isEmpty() ? new THREE.Vector3() : box.getCenter(new THREE.Vector3());
    const radius = Math.max(box.isEmpty() ? 0.08 : box.getSize(new THREE.Vector3()).length() * 0.62, 0.08);
    camera.position.copy(center).add(new THREE.Vector3(radius * 0.85, radius * 0.7, radius));
    camera.near = Math.max(0.001, radius / 80);
    camera.far = radius * 40;
    camera.lookAt(center);
    camera.updateProjectionMatrix();
    key.position.copy(center).add(new THREE.Vector3(radius, radius * 1.6, radius * 0.4));
    host.appendChild(renderer.domElement);
    renderer.render(scene, camera);
  } catch {
    renderer = null;
  }
  return () => {
    if (model?.parent === scene) scene.remove(model);
    renderer?.dispose();
    renderer?.domElement.remove();
    for (const light of lights) {
      light.removeFromParent();
      light.dispose();
    }
    scene.remove(guide);
    disposeDatumGuide(guide);
  };
}
