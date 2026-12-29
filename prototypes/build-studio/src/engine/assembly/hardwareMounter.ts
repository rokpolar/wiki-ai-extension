import * as THREE from 'three';
import type { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import {
  AIO_PORT_BLOCK_1,
  AIO_PORT_BLOCK_2,
  AIO_PORT_RAD_1,
  AIO_PORT_RAD_2,
  isAioCooler,
} from './aioBuilder';
import { alignAioRadiatorTank, detectAioBlockHoseLocalDir } from './aioOrientation';
import { assetUrl } from '../core/assetUrl';
import { isNearBlack } from '../rendering/caseMaterials';
import { applyPartFinishToGroup } from '../rendering/partMaterials';
import type { CaseDefinition } from '../domain/caseRegistry';
import { disposeObject3D, stripSandboxLightsAndCameras } from '../core/disposeThree';
import { getCatalogItem, ridgeStockFansFit } from '../domain/hardwareCatalog';
import { resolvePartFinish } from '../domain/partFinishes';
import {
  CATEGORY_SOCKET_PREFIX,
  MOUNT_INTERFACES,
  RAD_SOCKET_PREFIX,
  deriveMountInterface,
  isGpuSocket,
  matchSockets,
  mountToSocket,
  socketAcceptsInterface,
  socketFramesByPrefix,
  type SocketFrame,
} from './matingSystem';
import { batchStaticMeshes } from '../core/meshBatcher';
import { isControllableRgbMaterial } from '../simulation/rgbController';
import type { AluminumGrainSet } from '../rendering/pbrTextures';
import { buildProceduralPart, buildSocketCpuMount, type ProceduralKind } from './proceduralHardware';
import { canFitFanAtSocket, fanZoneOfSocket, getFanSizeMm } from './fanSlotLayout';
import { radiatorInterface, radiatorZoneRank } from './radiatorSlots';
import { chooseMount, seatPart } from './variableMounting';
import type {
  MountMeta,
  MountedHardwareEntry,
  PlannedMount,
  SandboxPreview,
  SocketAnchor,
  TrackedNode,
} from '../core/engineInternals';
import type {
  BuildSelection,
  HardwareCatalogItem,
  MountOptions,
  PartCategory,
  PartFinishId,
  StudioConfig,
  SocketId,
} from '../domain/types';

function findPort(root: THREE.Object3D, legacy: string, standard: string) {
  let hit: THREE.Object3D | undefined;
  root.traverse(node => {
    const name = node.name.toLowerCase();
    if (!hit && (name === legacy || name === standard)) hit = node;
  });
  return hit;
}

/**
 * Gives a waterblock GLB the hose ports it lacks: two fittings on its -Z face, or a twin beside the one port it
 * has. Markers point their +Z outward, like authored ones.
 */
export function addFallbackBlockPorts(wrapper: THREE.Object3D, inner: THREE.Object3D): void {
  const names = [AIO_PORT_BLOCK_1, AIO_PORT_BLOCK_2] as const;
  const authored = names.map((name, i) => findPort(inner, name, `port_tube_${i + 1}`));
  const missing = names.filter((_, i) => !authored[i]);
  if (missing.length === 0) return;
  wrapper.updateWorldMatrix(true, true);
  const toLocal = wrapper.matrixWorld.clone().invert();
  const body = new THREE.Box3().setFromObject(inner).applyMatrix4(toLocal);
  const center = body.isEmpty() ? new THREE.Vector3() : body.getCenter(new THREE.Vector3());
  const addMarker = (name: string) => {
    const marker = new THREE.Object3D();
    marker.name = name;
    wrapper.add(marker);
    return marker;
  };

  const twin = authored.find(Boolean);
  if (twin) {
    const side = detectAioBlockHoseLocalDir(wrapper) ?? new THREE.Vector3(0, 0, -1);
    const marker = addMarker(missing[0]);
    toLocal.multiply(twin.matrixWorld).decompose(marker.position, marker.quaternion, new THREE.Vector3());
    const along = new THREE.Vector3(side.z, 0, -side.x);
    const toCenter = along.dot(center.sub(marker.position)) < 0 ? -1 : 1;
    marker.position.addScaledVector(along, 0.022 * toCenter);
    return;
  }

  const fittingMat = new THREE.MeshStandardMaterial({ color: '#2b313c', metalness: 0.85, roughness: 0.25, fog: false });
  // Datum cooler frame: +Y = away from the IHS. Stay on the body, whatever sticks out of it.
  const faceZ = body.isEmpty() ? -0.038 : THREE.MathUtils.clamp(body.min.z, -0.06, -0.025);
  const y = body.isEmpty() ? 0.024 : Math.min(0.024, Math.max(0.008, body.max.y - 0.008));
  names.forEach((name, i) => {
    const x = center.x + (i === 0 ? 0.011 : -0.011);
    const collar = new THREE.Mesh(new THREE.CylinderGeometry(0.006, 0.0064, 0.014, 14), fittingMat);
    collar.rotation.x = Math.PI / 2;
    collar.position.set(x, y, faceZ - 0.005);
    collar.castShadow = true;
    wrapper.add(collar);
    const marker = addMarker(name);
    marker.position.set(x, y, faceZ - 0.012);
    marker.rotation.y = Math.PI;
  });
}

// ---- GLB hardware pool ------------------------------------------------------------------------------------

/** Live view of the engine's shared GLB hardware cache. */
export interface HardwareGlbLoader {
  readonly gltfLoader: GLTFLoader;
  readonly glbHardwarePool: Map<string, THREE.Group>;
  readonly glbLoadingPromises: Map<string, Promise<THREE.Group>>;
  readonly aluGrain: AluminumGrainSet;
  readonly sharedEngineTextures: ReadonlySet<THREE.Texture>;
  readonly disposed: boolean;
}

/**
 * Fetches, parses, normalizes and caches one hardware GLB (deduplicating concurrent requests).
 * Pooled wrappers stay cached until the engine disposes the pool.
 */
export async function loadPooledHardwareGlb(
  loader: HardwareGlbLoader,
  item: HardwareCatalogItem,
  opts?: { urlOverride?: string; isAioRadiator?: boolean }
): Promise<THREE.Group> {
  const url = opts?.urlOverride ?? item.glbUrl!;
  const isAioRadiator = Boolean(opts?.isAioRadiator);
  const cached = loader.glbHardwarePool.get(url);
  if (cached) return cached;

  let pending = loader.glbLoadingPromises.get(url);
  if (!pending) {
    pending = (async () => {
      const res = await fetch(assetUrl(url));
      if (!res.ok) {
        throw new Error(`Failed to fetch hardware GLB ${url}: ${res.status}`);
      }
      const buffer = await res.arrayBuffer();
      const gltf = await loader.gltfLoader.parseAsync(buffer, '');
      const wrapper = new THREE.Group();
      wrapper.name = isAioRadiator ? `glb_aio_rad_${item.id}` : `glb_${item.id}`;

      const inner = gltf.scene;
      inner.name = 'glb_inner_model';
      // Datum v2: the GLB origin IS its `mate_primary`, so the scene is used exactly as authored.
      prepareRealHardwareMaterials(inner, loader.aluGrain);
      wrapper.add(inner);

      // Attach dynamic coolant tube port markers for real GLB AIO blocks and radiators
      if (isAioRadiator) {
        const radPorts = [AIO_PORT_RAD_1, AIO_PORT_RAD_2] as const;
        for (let i = 0; i < 2; i++) {
          if (findPort(inner, radPorts[i], `port_rad_${i + 1}`)) continue;
          // Datum rad frame: +Y = into the case, +Z = front tank (long axis)
          const marker = new THREE.Object3D();
          marker.name = radPorts[i];
          marker.position.set(i === 0 ? -0.016 : 0.016, 0.031, 0.129);
          wrapper.add(marker);
        }
      } else if (isAioCooler(item) && (
        !findPort(inner, AIO_PORT_BLOCK_1, 'port_tube_1') ||
        !findPort(inner, AIO_PORT_BLOCK_2, 'port_tube_2')
      )) {
        addFallbackBlockPorts(wrapper, inner);
      }

      if (loader.disposed) {
        disposeObject3D(wrapper, loader.sharedEngineTextures);
        throw new Error('Engine disposed while loading hardware GLB');
      }
      // Slim-fan substitution needs the original per-screw bounds.
      if (!gltf.animations.length && !inner.getObjectByName('SickleFlow_frame')) batchStaticMeshes(inner, { rigidHardware: true });
      loader.glbHardwarePool.set(url, wrapper);
      return wrapper;
    })().finally(() => {
      loader.glbLoadingPromises.delete(url);
    });
    loader.glbLoadingPromises.set(url, pending);
  }

  return pending;
}

/** Shadow flags, tone normalization, anodized grain and RGB emissive registration for real hardware GLBs. */
export function prepareRealHardwareMaterials(root: THREE.Object3D, aluGrain: AluminumGrainSet): void {
  root.traverse((obj) => {
    if (!(obj instanceof THREE.Mesh)) return;
    obj.castShadow = true;
    obj.receiveShadow = true;

    const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
    const lowerNode = obj.name.toLowerCase();
    for (const m of mats) {
      if (!(m instanceof THREE.MeshStandardMaterial)) continue;
      m.fog = false;
      m.envMapIntensity = 1.15;

      const matName = m.name || '';
      const lowerMat = matName.toLowerCase();
      const isFixedLed = matName.startsWith('SFF_LED_Fixed_');
      const isStandardArgb =
        matName === 'SFF_LED_ARGB' || matName.startsWith('SFF_LED_RGB_');
      const rgbWordRe = /\b(rgb|led|diffuser)\b/i;
      // Black emissive never glows (a map or a name hit cannot light it), so it is never registered as RGB
      const emissiveLit = !isNearBlack(m.emissive) && m.emissiveIntensity > 0;
      const named = isFixedLed || isStandardArgb || rgbWordRe.test(lowerNode) || rgbWordRe.test(lowerMat);
      const hasEmissive = emissiveLit;
      if (named) m.userData.rgbNamed = true;

      // Material Normalizer Layer: unify tone across community/AI-authored GLBs
      if (!hasEmissive && !m.map && m.color.r < 0.008 && m.color.g < 0.009 && m.color.b < 0.011) {
        // Lift pure #000000 black to #16181d so AgX preserves edge highlights and depth
        m.color.set('#16181d');
      }
      if (
        (matName.startsWith('SFF_Alu_Anodized_') || matName.startsWith('SFF_Heatsink_Fin_')) &&
        // Preserve mirror polish and its authored reflection sharpness.
        !matName.startsWith('SFF_Alu_Anodized_Mirror_') &&
        !m.roughnessMap &&
        !m.bumpMap
      ) {
        m.roughnessMap = aluGrain.roughnessMap;
        m.bumpMap = aluGrain.bumpMap;
        m.bumpScale = 0.00008;
        m.roughness = THREE.MathUtils.clamp(m.roughness, 0.2, 0.42);
      } else if (matName.startsWith('SFF_Plastic_Matte_')) {
        m.metalness = Math.min(m.metalness, 0.08);
        m.roughness = THREE.MathUtils.clamp(m.roughness, 0.45, 0.72);
      }

      if (!hasEmissive && !m.metalnessMap && !/mirror/i.test(matName)) {
        if (/copper|heat.?pipe|구리|^Cu$/i.test(matName) && !m.roughnessMap) {
          m.metalness = .96;
          m.roughness = .21;
          m.envMapIntensity = 1.24;
        } else if (/pcb|solder.?mask/i.test(matName) && !m.roughnessMap) {
          m.metalness = .05;
          m.roughness = .64;
          m.envMapIntensity = .88;
        } else if (/SFF_Heatsink_Fin_|anodized|^aluminium fins/i.test(matName)) {
          m.metalness = /fin/i.test(matName) ? .94 : .84;
          m.envMapIntensity = 1.22;
        }
      }
      if (hasEmissive && !m.userData._rgbRegistered) {
        m.userData._rgbRegistered = true;
        m.userData.isRgb = true;
        m.userData.isFixedLed = isFixedLed;
        m.userData.rgbColor = `#${m.color.getHexString()}`;
        m.userData.rgbEmissiveHex = `#${m.emissive.getHexString()}`;
        m.userData.rgbIntensity = m.emissiveIntensity > 0 ? m.emissiveIntensity : 1.8;
        m.userData.isRealGlbRgb = true;
      }
    }
  });
}

/** GLB url a planned mount loads (the radiator GLB for an AIO's radiator mount). */
export function glbUrlOf(m: PlannedMount): string | undefined {
  return m.isAioRadiator ? m.item.radiatorGlbUrl : m.item.glbUrl;
}

// ---- Mount planning ---------------------------------------------------------------------------------------

/**
 * Decides which sockets the selection occupies. Sockets are matched on `mountInterface`: a part whose interface
 * no socket of its family accepts (e.g. an ATX PSU on an SFX bracket) is reported and left unmounted.
 */
export function planMounts(
  selection: BuildSelection,
  sockets: ReadonlyMap<SocketId, SocketAnchor>,
  caseSocketFrames: ReadonlyMap<SocketId, SocketFrame>,
  mountOptions: MountOptions,
  caseName: string,
): { mounts: PlannedMount[]; warnings: string[] } {
  const frames = new Map<SocketId, SocketFrame>();
  for (const [id, sock] of sockets) frames.set(id, sock.frame);
  const mounts: PlannedMount[] = [];
  const warnings: string[] = [];
  /** `exclusiveGroup`s already taken by a planned mount (shared by parts, radiator and every fan zone). */
  const claimedGroups = new Set<string>();
  /** Fan slots behind a radiator that is mounted on them. */
  const coveredFanSlots = new Set<SocketId>();
  const claimGroupOf = (socketId: SocketId) => {
    const group = frames.get(socketId)?.exclusiveGroup;
    if (group) claimedGroups.add(group);
  };
  /** Sizes of the fans planned so far, filled as fan mounts are added (neighbour fit checks). */
  const mountedFanSizes = new Map<SocketId, number>();
  const pushFan = (item: HardwareCatalogItem, kind: 'fan_top' | 'fan_rear', frame: SocketFrame) => {
    mounts.push({ item, kind, socketId: frame.name, isAioRadiator: false });
    mountedFanSizes.set(frame.name, getFanSizeMm(item));
    if (frame.exclusiveGroup) claimedGroups.add(frame.exclusiveGroup);
  };

  const claim = (
    item: HardwareCatalogItem,
    prefix: string,
    mountInterface: string,
    kind: ProceduralKind,
    limit = Number.POSITIVE_INFINITY,
    isAioRadiator = false
  ) => {
    // The optional side PSU bracket shares the radiator bay.
    const sideOccupied = aioActive && item.category === 'psu' && mountOptions.psuPosition === 'side'
      && frames.has('socket_psu_sfx_side') && frames.get('socket_rad_top')?.exclusiveGroup === 'side_bay';
    if (sideOccupied) warnings.push('측면 라디에이터와 간섭을 피하기 위해 전면 SFX 브래킷을 사용합니다.');
    const choice = sideOccupied ? undefined : chooseMount(frames, item, mountInterface, mountOptions, caseSocketFrames);
    if (choice) {
      mounts.push({ item, kind, isAioRadiator, ...choice });
      claimGroupOf(choice.socketId);
      return;
    }
    const family = socketFramesByPrefix(frames, prefix);
    if (family.length === 0) return; // the case simply has no such slot
    const hosts = matchSockets(frames, prefix, mountInterface);
    if (isAioRadiator) hosts.sort((a, b) => radiatorZoneRank(a.name) - radiatorZoneRank(b.name));
    hosts.splice(limit);
    if (hosts.length === 0) {
      warnMismatch(item, mountInterface, family);
      return;
    }
    for (const host of hosts) {
      mounts.push({ item, kind, socketId: host.name, isAioRadiator });
      claimGroupOf(host.name);
      for (const slot of host.coversFanSlots ?? []) coveredFanSlots.add(slot);
    }
  };
  const warnMismatch = (item: HardwareCatalogItem, mountInterface: string, family: readonly SocketFrame[]) => {
    const accepted = [...new Set(family.flatMap((f) => [f.mountInterface, ...f.compatibleInterfaces]))];
    warnings.push(
      `${item.name}(${mountInterface})은(는) ${caseName}의 소켓(${accepted.join(', ')})과 ` +
        '인터페이스가 맞지 않아 장착되지 않았습니다'
    );
  };
  const itemInterfaceOf = (item: HardwareCatalogItem) =>
    item.mountInterface ??
    deriveMountInterface(item.category, item.formFactor ?? item.specs.formFactor, item.specs.fanSizeMm ?? item.specs.widthMm);
  const fanSlots = mountOptions.fanSlots;

  /**
   * One fan zone, socket by socket: an explicit `fanSlots` part wins, `partId: null` keeps the slot empty, and an
   * untouched slot falls back to the zone's category selection (`fallback`, if any). Returns whether any fan mounted
   * from an override, so the category's interface warning only fires when the zone really stayed empty.
   */
  const planFanZone = (
    prefix: string,
    kind: 'fan_top' | 'fan_rear',
    fallback?: { item: HardwareCatalogItem; limit: number },
  ) => {
    const family = socketFramesByPrefix(frames, prefix);
    if (family.length === 0) return;
    const fallbackIface = fallback && itemInterfaceOf(fallback.item);
    const fallbackMatches = fallback && fallbackIface ? matchSockets(frames, prefix, fallbackIface) : [];
    // The category selection owns its default slots first; a slot the user moved / emptied is NOT backfilled by
    // the next matching socket (a single rear fan moved off `rear_1` must not respawn on `rear_2`).
    const defaultSlots = fallbackMatches.slice(0, fallback?.limit ?? 0);
    const fallbackHosts = new Set(
      defaultSlots.filter((f) => fanSlots?.[f.name]?.partId === undefined).map((f) => f.name)
    );
    let overrideMounted = false;
    for (const frame of family) {
      const partId = fanSlots?.[frame.name]?.partId;
      if (partId === null) continue;
      if (coveredFanSlots.has(frame.name)) {
        const item = partId ? getCatalogItem(partId) : undefined;
        if (item) warnings.push(`${item.name}은(는) ${frame.name} 소켓에 라디에이터가 있어 장착되지 않았습니다`);
        continue;
      }
      const groupTaken = Boolean(frame.exclusiveGroup && claimedGroups.has(frame.exclusiveGroup));
      if (typeof partId === 'string') {
        const item = getCatalogItem(partId);
        if (!item || !socketAcceptsInterface(frame, itemInterfaceOf(item))) continue;
        if (groupTaken) {
          warnings.push(
            `${item.name}은(는) ${frame.name} 소켓이 다른 부품과 같은 장착 영역(${frame.exclusiveGroup})을 ` +
              '공유해 장착되지 않았습니다'
          );
          continue;
        }
        const fits = canFitFanAtSocket({
          targetSocketId: frame.name,
          fanSizeMm: getFanSizeMm(item),
          frames,
          mountedFanSizes,
          options: mountOptions,
        });
        if (!fits) {
          warnings.push(`${item.name}은(는) ${frame.name} 소켓에서 이웃 팬과 겹쳐 장착되지 않았습니다`);
          continue;
        }
        pushFan(item, kind, frame);
        overrideMounted = true;
        continue;
      }
      if (fallback && fallbackHosts.has(frame.name) && !groupTaken) pushFan(fallback.item, kind, frame);
    }
    if (fallback && fallbackIface && fallbackMatches.length === 0 && !overrideMounted) {
      warnMismatch(fallback.item, fallbackIface, family);
    }
  };

  const cooler = getCatalogItem(selection.cooler);
  const aioActive = isAioCooler(cooler);
  const caseHasOwnGpuSocket = [...caseSocketFrames.keys()].some(isGpuSocket);
  const categories: PartCategory[] = ['mobo', 'ram', 'gpu', 'psu', 'cooler'];
  for (const category of categories) {
    const item = getCatalogItem(selection[category]);
    if (!item) continue;
    if (selection.mobo && !mounts.some(m => m.kind === 'mobo') &&
        (category === 'cooler' || category === 'ram' ||
         (category === 'gpu' && !caseHasOwnGpuSocket &&
          mountOptions.gpuMountMode === 'horizontal'))) continue;
    const mountInterface = item.mountInterface ?? deriveMountInterface(category, item.formFactor ?? item.specs.formFactor);
    const limit = category === 'ram' ? Number.POSITIVE_INFINITY : 1;
    claim(item, CATEGORY_SOCKET_PREFIX[category], mountInterface, category, limit);
  }
  // The radiator claims its bay (`exclusiveGroup`) before any fan zone is planned.
  if (aioActive && cooler && mounts.some(m => m.kind === 'cooler')) {
    const size = cooler.specs.radiatorSizeMm;
    claim(cooler, RAD_SOCKET_PREFIX, size ? radiatorInterface(size) : MOUNT_INTERFACES.rad, 'aio_radiator', 1, true);
  }
  // With an AIO the top sockets belong to its radiator, not to a standalone fan, unless that sits in another zone.
  if (!aioActive || mounts.some(m => m.isAioRadiator && !m.socketId.startsWith('socket_rad_top'))) {
    const topItem = getCatalogItem(selection.fan_top);
    planFanZone(CATEGORY_SOCKET_PREFIX.fan_top, 'fan_top',
      topItem ? { item: topItem, limit: Number.POSITIVE_INFINITY } : undefined);
  }
  const rearItem = getCatalogItem(selection.fan_rear);
  planFanZone(CATEGORY_SOCKET_PREFIX.fan_rear, 'fan_rear',
    rearItem ? { item: rearItem, limit: Math.max(1, rearItem.fanCount ?? 1) } : undefined);
  // Front / bottom / side fans are empty by default and only mount from explicit `fanSlots` picks.
  for (const zone of ['front', 'bottom', 'side'] as const) planFanZone(`socket_fan_${zone}_`, 'fan_top');
  return { mounts, warnings };
}

/** Shows / hides case-authored stock parts (Mood top fan, Ridge plug / fans / slot covers, PSU brackets). */
export function applyCaseHardwareVisibility(
  caseDef: CaseDefinition,
  caseRoot: THREE.Object3D,
  caseNodes: readonly TrackedNode[],
  mounts: readonly PlannedMount[],
  selection: BuildSelection,
  options: MountOptions,
): void {
  if (caseDef.id === 'fractal-design-mood') {
    const stock = caseRoot.getObjectByName('F01_Dynamic_180');
    const replaced = mounts.some(m => m.socketId === 'socket_fan_top_1');
    stock?.children.forEach(mesh => { mesh.visible = !replaced; });
  }
  if (caseDef.id === 'fractal-design-north') {
    const hasCustomFront = mounts.some(m => m.socketId.startsWith('socket_fan_front_'));
    caseRoot.traverse((obj) => {
      if (obj.name.startsWith('Aspect_140_')) obj.visible = !hasCustomFront;
    });
  }
  if (caseDef.id === 'fractal-design-ridge') {
    const gpu = mounts.find(m => m.kind === 'gpu')?.item;
    const plug = caseRoot.getObjectByName('Ridge_AC_plug');
    if (plug) {
      // The inlet centers differ on the SF1000 and Loki. Coordinates are local mm.
      const loki = selection.psu === 'loki-1000-sfxl';
      plug.visible = !!selection.psu && !options.psuFlip;
      plug.position.set(loki ? 10 : 6.75, loki ? 37.2 : 37.89, 54);
    }
    const fans = caseRoot.getObjectByName('F01_RidgeFans');
    const showFans = ridgeStockFansFit(gpu, mounts.some(m => m.isAioRadiator));
    fans?.children.forEach(mesh => { mesh.visible = showFans; });
    const occupied = gpu ? Math.ceil(gpu.specs.slots ?? (gpu.specs.heightMm ?? 40) / 20.32) : 0;
    for (let i = 0; i < 3; i++) {
      const cover = caseRoot.getObjectByName('Ridge_slot_' + i);
      if (cover) cover.visible = i < 3 - occupied;
    }
  }
  const bay = mounts.find(m => m.kind === 'psu')?.socketId;
  const bracket = bay === 'socket_psu_atx' ? 'ATX' : bay === 'socket_psu_sfx_side' ? 'Side' : 'SFX';
  for (const node of caseNodes) {
    if (/^S01_(ATX|Side|SFX)_Bracket/.test(node.label)) {
      for (const mesh of node.object.children) mesh.visible = node.label.startsWith('S01_' + bracket);
    }
  }
}

// ---- Seating ----------------------------------------------------------------------------------------------

/** Live view of the engine state that mounting reads and mutates. */
export interface HardwareMountHost {
  readonly sockets: Map<SocketId, SocketAnchor>;
  readonly mountedHardware: Map<SocketId, MountedHardwareEntry>;
  readonly mountMeta: Map<SocketId, MountMeta>;
  readonly glbHardwarePool: ReadonlyMap<string, THREE.Group>;
  readonly boardSocketFrames: Map<SocketId, SocketFrame>;
  readonly mountOptions: MountOptions;
  readonly rgbEnabled: boolean;
  readonly partFinishes: StudioConfig['partFinishes'];
  readonly fanTopItem: HardwareCatalogItem | null;
  readonly sharedEngineTextures: ReadonlySet<THREE.Texture> | undefined;
  readonly sandboxPreview: SandboxPreview | null;
  layoutDirty: boolean;
  setBoardFrames(board: THREE.Object3D | null): void;
  syncSocketAnchors(): void;
}

/**
 * Finish selected for a mount. A radiator follows its cooler. A fan socket's own finish wins; only the top and rear
 * zones then fall back to their category, so recolouring the top fans never repaints front, bottom or side ones.
 */
export function resolveMountFinishId(
  host: Pick<HardwareMountHost, 'mountOptions' | 'partFinishes'>,
  mount: Pick<PlannedMount, 'item' | 'socketId' | 'isAioRadiator'>,
): PartFinishId {
  if (mount.isAioRadiator) return host.partFinishes.cooler ?? 'default';
  if (!mount.socketId.startsWith('socket_fan_')) return host.partFinishes[mount.item.category] ?? 'default';
  const zone = fanZoneOfSocket(mount.socketId);
  const zoneFinish = zone === 'top' ? host.partFinishes.fan_top : zone === 'rear' ? host.partFinishes.fan_rear : undefined;
  return host.mountOptions.fanSlots?.[mount.socketId]?.finishId ?? zoneFinish ?? 'default';
}

export function seatHardware(
  host: HardwareMountHost,
  mount: PlannedMount,
  socket: SocketAnchor,
  group: THREE.Group,
  pooled: boolean,
  ownedMaterials: THREE.Material[] = [],
) {
  const plate = mount.adapter && host.glbHardwarePool.get(mount.adapter.glbUrl);
  if (mount.isAioRadiator) {
    mountToSocket(socket.anchor, group);
    alignAioRadiatorTank(group);
  } else seatPart(socket.anchor, group, mount.item, host.mountOptions,
    isAioCooler(mount.item), mount.adapter, plate, mount.socketId, socket.frame.fanDefaultDir);
  host.mountedHardware.set(mount.socketId, { group, pooled, plate, ownedMaterials });
  host.mountMeta.set(mount.socketId, {
    category: mount.isAioRadiator ? 'aio_radiator' : mount.item.category,
    label: mount.isAioRadiator ? `${mount.item.name} 라디에이터` : mount.item.name,
    partId: mount.item.id,
    partName: mount.item.name,
  });
}

export function mountProcedural(host: HardwareMountHost, mount: PlannedMount): void {
  const socket = host.sockets.get(mount.socketId);
  if (!socket || host.mountedHardware.has(mount.socketId)) return;
  const group = buildProceduralPart(
    mount.kind,
    mount.item,
    host.rgbEnabled,
    host.partFinishes,
    host.fanTopItem,
    resolveMountFinishId(host, mount)
  );
  seatHardware(host, mount, socket, group, false);
  if (mount.kind === 'mobo') {
    host.setBoardFrames(group);
    attachSocketCpu(host, group, mount.item);
  }
}

/**
 * Gives `root` its own copies of the LED and diffuser materials, which `RgbController` recolours and relights.
 * Textures stay shared with the pool.
 */
function detachRgbMaterials(root: THREE.Object3D): THREE.Material[] {
  const copies = new Map<THREE.Material, THREE.Material>();
  const own = (material: THREE.Material): THREE.Material => {
    if (!isControllableRgbMaterial(material)) return material;
    let copy = copies.get(material);
    if (!copy) copies.set(material, copy = material.clone());
    return copy;
  };
  root.traverse((node) => {
    if (!(node instanceof THREE.Mesh)) return;
    node.material = Array.isArray(node.material) ? node.material.map(own) : own(node.material);
  });
  return [...copies.values()];
}

function hasRgbMaterials(root: THREE.Object3D): boolean {
  let found = false;
  root.traverse((node) => {
    if (node instanceof THREE.Mesh) found ||= [node.material].flat().some(isControllableRgbMaterial);
  });
  return found;
}

/** Mounts a pooled GLB; a second socket needing the same part (DIMM, fan, ...) gets a clone sharing its GPU data. */
export function mountPooledGlb(host: HardwareMountHost, mount: PlannedMount, pooled: THREE.Group): void {
  const socket = host.sockets.get(mount.socketId);
  if (!socket || host.mountedHardware.has(mount.socketId)) return;
  const inUse = new Set<THREE.Object3D>();
  for (const entry of host.mountedHardware.values()) inUse.add(entry.group);
  // Keep the cache as authored: its stock fan pair when fitting a slim replacement, its LEDs and its colours.
  const replaceFan = mount.isAioRadiator && socket.frame.rearFanDepthMm != null;
  const rgb = hasRgbMaterials(pooled);
  const activeFinish = resolvePartFinish(mount.item, resolveMountFinishId(host, mount));
  const group = replaceFan || rgb || activeFinish !== null || inUse.has(pooled) ? pooled.clone(true) : pooled;
  // Disjoint sets: the finish never touches controllable LED materials, so nothing is disposed twice.
  const rgbOwned = rgb ? detachRgbMaterials(group) : [];
  const finishOwned = activeFinish
    ? applyPartFinishToGroup(group, mount.item, activeFinish, mount.isAioRadiator ? 'aio_radiator' : mount.item.category)
    : [];
  seatHardware(host, mount, socket, group, true, [...rgbOwned, ...finishOwned]);
  if (mount.kind === 'mobo') {
    host.setBoardFrames(group);
    attachSocketCpu(host, group, mount.item);
  }
  if (host.sandboxPreview && host.sandboxPreview.socketId === mount.socketId) {
    group.visible = false;
    host.sandboxPreview.hiddenGroup = group;
  }
}

/**
 * Mounts every procedural part and already-cached GLB synchronously (no flicker on part swaps) and returns the
 * mounts that still need a fetch. The board goes first so its own `socket_*` frames are adopted before
 * RAM / cooler / GPU are seated.
 */
export function mountAvailable(
  host: HardwareMountHost,
  mounts: readonly PlannedMount[],
  glbFailedIds: ReadonlySet<string>,
): PlannedMount[] {
  const order: Record<ProceduralKind, number> = {
    mobo: 0, ram: 1, gpu: 1, psu: 1, cooler: 1, aio_radiator: 1, fan_top: 1, fan_rear: 1,
  };
  const toFetch: PlannedMount[] = [];
  for (const mount of [...mounts].sort((x, y) => order[x.kind] - order[y.kind])) {
    const url = glbUrlOf(mount);
    if (mount.adapter && !host.glbHardwarePool.has(mount.adapter.glbUrl)) {
      toFetch.push(mount);
      continue;
    }
    if (!url || glbFailedIds.has(mount.item.id)) {
      mountProcedural(host, mount);
      continue;
    }
    const cached = host.glbHardwarePool.get(url);
    if (cached) mountPooledGlb(host, mount, cached);
    else toFetch.push(mount);
  }
  return toFetch;
}

/**
 * Seats a socket-standard CPU on the mounted board, IHS flush with the cooler datum.
 * Explode travel is half the cooler's so the package lifts between the board and the coldplate.
 */
export function attachSocketCpu(host: HardwareMountHost, board: THREE.Object3D, item: HardwareCatalogItem): void {
  const previous = host.mountedHardware.get('socket_cpu');
  if (previous) {
    host.sockets.get('socket_cpu')?.anchor.remove(previous.group);
    if (!previous.pooled) disposeObject3D(previous.group, host.sharedEngineTextures);
    host.mountedHardware.delete('socket_cpu');
  }
  host.boardSocketFrames.delete('socket_cpu');
  const cooler = host.boardSocketFrames.get('socket_cooler_cpu');
  if (!cooler) {
    host.syncSocketAnchors();
    return;
  }
  const built = buildSocketCpuMount(board, item, cooler);
  host.boardSocketFrames.set('socket_cpu', {
    name: 'socket_cpu',
    mountInterface: built.mountInterface,
    compatibleInterfaces: [],
    exclusiveGroup: 'cpu_package',
    spineFactor: 0,
    extraTravel: built.extraTravel,
    position: built.position,
    quaternion: built.quaternion,
  });
  host.syncSocketAnchors();
  const sock = host.sockets.get('socket_cpu');
  if (!sock) {
    disposeObject3D(built.mesh, host.sharedEngineTextures);
    return;
  }
  mountToSocket(sock.anchor, built.mesh);
  host.mountedHardware.set('socket_cpu', { group: built.mesh, pooled: false });
  host.layoutDirty = true;
}

/** Detaches every mounted part; procedural parts are disposed, pooled GLBs stay cached. */
export function clearMountedHardware(
  mountedHardware: Map<SocketId, MountedHardwareEntry>,
  mountMeta: Map<SocketId, MountMeta>,
  sharedTextures: ReadonlySet<THREE.Texture> | undefined,
): void {
  for (const entry of mountedHardware.values()) {
    entry.group.removeFromParent();
    entry.plate?.removeFromParent();
    // Replacement geometry is local to the mount. Materials belong to the pool.
    // Its blades share one geometry, so collect before disposing.
    const replacementGeometries = new Set<THREE.BufferGeometry>();
    for (const child of entry.group.children) {
      if (child.userData.replacementFan) child.traverse(n => {
        if (n instanceof THREE.Mesh) replacementGeometries.add(n.geometry);
      });
    }
    for (const geometry of replacementGeometries) geometry.dispose();
    // Their textures belong to the pool.
    for (const material of entry.ownedMaterials ?? []) material.dispose();
    // Only dispose procedural hardware; pooled real GLBs stay cached until engine.dispose()
    if (!entry.pooled) {
      disposeObject3D(entry.group, sharedTextures);
    }
  }
  mountedHardware.clear();
  mountMeta.clear();
}

// ---- Sandbox preview --------------------------------------------------------------------------------------

/** First socket a datum-v2 part of `category` would occupy; an AIO's radiator goes to the case instead of the CPU. */
export function findSandboxSocket(
  sockets: ReadonlyMap<SocketId, SocketAnchor>,
  category: PartCategory,
  radiator = false,
): { socketId: SocketId; socket: SocketAnchor } | null {
  const frames = new Map<SocketId, SocketFrame>();
  for (const [id, sock] of sockets) frames.set(id, sock.frame);
  const host = socketFramesByPrefix(frames, radiator ? RAD_SOCKET_PREFIX : CATEGORY_SOCKET_PREFIX[category])[0];
  const socketId = host?.name;
  const socket = socketId ? sockets.get(socketId) : undefined;
  return socketId && socket ? { socketId, socket } : null;
}

export function applySandboxTransform(
  wrapper: THREE.Object3D,
  rotDeg: readonly [number, number, number],
  offsetMm: readonly [number, number, number],
): void {
  wrapper.rotation.set(
    THREE.MathUtils.degToRad(rotDeg[0]),
    THREE.MathUtils.degToRad(rotDeg[1]),
    THREE.MathUtils.degToRad(rotDeg[2])
  );
  wrapper.position.set(offsetMm[0] * 0.001, offsetMm[1] * 0.001, offsetMm[2] * 0.001);
}

/**
 * Wraps the contributor's GLB and seats it on `socket`, hiding the part currently mounted there.
 * Ownership of `sourceGroup` stays with the caller.
 */
export function attachSandboxPreview(
  socketId: SocketId,
  socket: SocketAnchor,
  mountedHardware: ReadonlyMap<SocketId, MountedHardwareEntry>,
  sourceGroup: THREE.Group,
  transform?: { rotDeg: [number, number, number]; offsetMm: [number, number, number] },
): SandboxPreview {
  const existing = mountedHardware.get(socketId)?.group ?? null;
  if (existing) existing.visible = false;

  stripSandboxLightsAndCameras(sourceGroup);
  sourceGroup.traverse((obj) => {
    if (obj instanceof THREE.Mesh) {
      obj.castShadow = true;
      obj.receiveShadow = true;
    }
  });

  const wrapper = new THREE.Group();
  wrapper.name = 'sandbox_preview_wrapper';
  wrapper.add(sourceGroup);
  applySandboxTransform(wrapper, transform?.rotDeg ?? [0, 0, 0], transform?.offsetMm ?? [0, 0, 0]);

  socket.anchor.add(wrapper);
  return { socketId, wrapper, sourceGroup, hiddenGroup: existing };
}

/** Removes the preview wrapper (never disposing the caller-owned source) and re-shows the hidden part. */
export function detachSandboxPreview(preview: SandboxPreview): void {
  const { wrapper, sourceGroup, hiddenGroup } = preview;
  wrapper.remove(sourceGroup);
  wrapper.parent?.remove(wrapper);
  if (hiddenGroup) {
    hiddenGroup.visible = true;
  }
}
