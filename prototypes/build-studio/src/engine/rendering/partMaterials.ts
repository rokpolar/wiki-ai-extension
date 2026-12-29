import * as THREE from 'three';
import type { CaseFinishSpec, HardwareCatalogItem, PartCategory } from '../domain/types';
import { getDefaultPartFinishId } from '../domain/partFinishes';
import { isControllableRgbMaterial } from '../simulation/rgbController';

export type PartFinishCategory = PartCategory | 'aio_radiator';

type PartZone = 'primary' | 'secondary' | 'accent';

const EXPLICIT_ZONES: ReadonlyArray<[RegExp, PartZone]> = [
  [/^SFF_(?:Part|Case)_Primary/i, 'primary'],
  [/^SFF_(?:Part|Case)_Secondary/i, 'secondary'],
  [/^SFF_Part_Accent/i, 'accent'],
];

/** Electronics, glass, rubber, fasteners and markings. Short words match whole tokens: `tin` must not hit `Satin`. */
const FIXED_SURFACE =
  /glass|pcb|ic_package|print|badge|void|rubber|silicone|elastomer|screw|logo|label|screen|display|(?:^|_)(?:ic|pads?|tin|mark)(?:_|$)/;
/** Bare bearing, shaft and motor metal, also inside a rotor. Powder-coated steel is a painted surface instead. */
const BEARING_METAL = /(?:^|_)(?:steel(?!_powder)|brass|shaft|motor)(?:_|$)|bearing/;
const BARE_METAL = /copper|nickel|(?:^|_)ni(?:_|$)/;
/** Finish ids that stand for plating or coating the pipes and coldplate as well as the fins. */
const COATS_BARE_METAL = /copper|silver|black.*(?:heatsink|coat|fin)/;
const BRIGHT_HARDWARE = /gr[ae]y|clip|chrome/;

const ROTOR = /rotor|blade|impeller|axial.?fan/i;
// `sterrox` / `inset` and `ivory` are the blade and frame materials of the NF-A12x25 GLB.
// `pps` and `claret` are the fan frames of the PA120 and AXP90-X47 GLBs.
const FAN_SECONDARY = /lcp|brown|sand|frost|sterrox|inset|claret|(?:^|_)pps(?:_|$)/;
const FAN_PRIMARY = /frame|shell|shroud|housing|body|slate|plastic_matte|ivory/;
const COOLER_PRIMARY =
  /heatsink_fin|(?:^|_)(?:fins?|gun|edge)(?:_|$)|alu_anodized|steel_powder|black_satin|frame|shell|shroud|slate|plastic_matte_(?:white|black|charcoal)/;
// `alloy` is the B850-I heatsinks, `titanium` the RTX 5090 FE frame and `ridge` the Trident Z5 armor.
const OTHER_PRIMARY =
  /anodized|alumin(?:i)?um|steel_powder|shell|shroud|frame|heatsink|spreader|cover|body|chassis|backplate|titanium|(?:^|_)(?:fins?|alloy|ridge)(?:_|$)/;
/** Dark inlays beside a lighter frame (RTX 5090 FE); `Graphite powder coat` and the like are not inlays. */
const OTHER_SECONDARY = /^graphite(?:_\d+)?$/;
const PLASTIC = /plastic|pps|lcp|claret|frame|rotor|blade|impeller/;
const METAL_SURFACE = /(?:^|_)(?:fins?|alu|gun|steel)(?:_|$)|anodized|heatsink|satin|metal|copper|nickel/;

/** `Black satin.001` → `black_satin_001`, `SFF_Plastic_Matte_PrintRed` → `sff_plastic_matte_print_red`. */
function tokenize(name: string): string {
  return name.replace(/([a-z])([A-Z])/g, '$1_$2').toLowerCase().replace(/[^a-z0-9]+/g, '_');
}

function isInsideRotor(mesh: THREE.Object3D, root: THREE.Object3D): boolean {
  for (let node: THREE.Object3D | null = mesh; node && node !== root; node = node.parent) {
    if (node.userData.isRotorPivot || ROTOR.test(node.name)) return true;
  }
  return false;
}

function luminance({ r, g, b }: THREE.Color): number {
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function isBrightHardware(material: THREE.MeshStandardMaterial, name: string): boolean {
  return BRIGHT_HARDWARE.test(name) && material.metalness >= 0.7 && luminance(material.color) > 0.35;
}

function isPlastic(name: string): boolean {
  return PLASTIC.test(name) && !/anodized|(?:^|_)(?:alu|steel)(?:_|$)/.test(name);
}

/** Colour a material takes, or null when it keeps its own. The named contract wins over the name heuristics. */
function zoneOf(
  material: THREE.MeshStandardMaterial,
  mesh: THREE.Mesh,
  inRotor: boolean,
  fixedTokens: readonly string[],
  finish: CaseFinishSpec,
  soldInCopper: boolean,
  category: PartFinishCategory,
): PartZone | null {
  const raw = material.name;
  if (isControllableRgbMaterial(material as THREE.Material) || /^SFF_LED_/i.test(raw)) return null;
  if (material.userData.isPowerLed || material.userData.isFixedLed) return null;
  if (/^SFF_(?:Part|Case)_Fixed_/i.test(raw)) return null;
  const names = [raw.toLowerCase(), mesh.name.toLowerCase()];
  if (fixedTokens.some((token) => names.some((name) => name.includes(token)))) return null;

  const explicit = EXPLICIT_ZONES.find(([pattern]) => pattern.test(raw))?.[1];
  if (material.map && !(explicit && /^SFF_Part_/i.test(raw))) return null;
  if (explicit) return explicit;

  const name = tokenize(raw);
  if (FIXED_SURFACE.test(name)) return null;
  const isFan = category === 'fan_top' || category === 'fan_rear';
  const isCooler = category === 'cooler' || category === 'aio_radiator';
  if (BARE_METAL.test(name) && !/heatsink_fin/.test(name)) {
    // Near-black copper or nickel is already coated, so it takes the colour of the fins.
    const coated = COATS_BARE_METAL.test(finish.id) || (soldInCopper && name.includes('copper'))
      || luminance(material.color) < 0.08;
    return isCooler && coated ? 'primary' : null;
  }
  if (BEARING_METAL.test(name)) return null;
  if (isBrightHardware(material, name)) return null;
  if (inRotor || ROTOR.test(name)) return 'secondary';
  if (!isFan && !isCooler) {
    if (OTHER_SECONDARY.test(name)) return 'secondary';
    // The armor of the Trident Z5 is partly `gun`; elsewhere that is connector hardware.
    return OTHER_PRIMARY.test(name) || (category === 'ram' && /^gun(?:_|$)/.test(name)) ? 'primary' : null;
  }
  if (FAN_SECONDARY.test(name)) return 'secondary';
  if ((isFan ? FAN_PRIMARY : COOLER_PRIMARY).test(name)) {
    // Grey plastic is a blade or fan colour; grey powder-coated steel belongs to the body.
    if (/plastic.*gr[ae]y/.test(name)) return 'secondary';
    // A two-tone cooler finish pairs a metal heatsink with a fan in the second colour.
    return isCooler && finish.isTwoTone && isPlastic(name) ? 'secondary' : 'primary';
  }
  return /gr[ae]y/.test(name) ? 'secondary' : null;
}

/** `clone()` drops the shader callbacks (baked occlusion, perforation) that the copied `userData` flags describe. */
function cloneMaterial(source: THREE.MeshStandardMaterial): THREE.MeshStandardMaterial {
  const clone = source.clone();
  for (const key of ['onBeforeCompile', 'customProgramCacheKey', 'onBeforeRender'] as const) {
    if (Object.hasOwn(source, key)) Object.assign(clone, { [key]: source[key] });
  }
  return clone;
}

function paint(
  material: THREE.MeshStandardMaterial, zone: PartZone, finish: CaseFinishSpec, plastic: boolean,
): void {
  if (zone === 'accent') {
    material.color.set(finish.railHex);
    return;
  }
  const secondary = zone === 'secondary';
  material.color.set(secondary ? finish.secondaryHex : finish.albedoHex);
  let metalness = secondary ? finish.secondaryMetalness ?? finish.metalness : finish.metalness;
  let roughness = secondary ? finish.secondaryRoughness ?? finish.roughness : finish.roughness;
  if (plastic) {
    metalness = Math.min(metalness, 0.18);
    roughness = Math.max(roughness, 0.42);
  } else if (metalness >= 0.3 && METAL_SURFACE.test(tokenize(material.name))) {
    // Below 0.3 the finish is a powder coat, which hides the metal underneath.
    metalness = Math.max(metalness, 0.45);
  }
  material.metalness = metalness;
  material.roughness = roughness;
}

/**
 * Paints `finish` onto one mounted copy of a part. Every painted material is replaced by a clone, so pooled
 * materials are never written; textures stay shared with the pool.
 * @returns the clones, which the caller must dispose together with the mount.
 */
export function applyPartFinishToGroup(
  group: THREE.Object3D,
  item: HardwareCatalogItem,
  finish: CaseFinishSpec,
  category: PartFinishCategory,
): THREE.Material[] {
  const fixedTokens = (item.fixedParts ?? [])
    .flatMap((part) => part.materialMatch ?? [])
    .map((token) => token.trim().toLowerCase())
    .filter(Boolean);
  const isFan = category === 'fan_top' || category === 'fan_rear';
  // On a cooler sold in bare copper, copper is the body: its other colorways coat it.
  const soldInCopper = /copper/.test(getDefaultPartFinishId(item));
  // One source can serve both the frame and the blades, so clones are shared per zone and surface.
  const clones = new Map<THREE.Material, Map<string, THREE.Material>>();
  const owned: THREE.Material[] = [];

  group.traverse((node) => {
    if (!(node instanceof THREE.Mesh)) return;
    const inRotor = isInsideRotor(node, group);
    const recolor = (material: THREE.Material): THREE.Material => {
      if (!(material instanceof THREE.MeshStandardMaterial)) return material;
      const zone = zoneOf(material, node, inRotor, fixedTokens, finish, soldInCopper, category);
      if (!zone) return material;
      const plastic = isFan || inRotor || isPlastic(tokenize(material.name));
      const key = `${zone}:${plastic}`;
      let variants = clones.get(material);
      if (!variants) clones.set(material, variants = new Map());
      const existing = variants.get(key);
      if (existing) return existing;
      const clone = cloneMaterial(material);
      paint(clone, zone, finish, plastic);
      variants.set(key, clone);
      owned.push(clone);
      return clone;
    };
    node.material = Array.isArray(node.material) ? node.material.map(recolor) : recolor(node.material);
  });
  return owned;
}
