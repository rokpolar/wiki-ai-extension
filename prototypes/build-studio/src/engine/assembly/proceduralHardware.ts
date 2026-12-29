import type * as THREE from 'three';
import type { HardwareCatalogItem, PartCategory, PartFinishId } from '../domain/types';
import { buildAioRadiatorStack, buildAioWaterblock, isAioCooler } from './aioBuilder';
import { deriveMountInterface } from './matingSystem';
import { resolvePartFinishOverride, toDatum, type PartFinishOverride } from './procedural/materials';
import { buildFan, createFanAssembly } from './procedural/fans';
import { buildMotherboard, buildRam } from './procedural/motherboardAndRam';
import { buildGpu, buildPsu } from './procedural/gpuAndPsu';
import { buildCpuCooler } from './procedural/cpuCooler';

/**
 * Generates studio-ready parametric stand-ins for parts without a (loadable) GLB.
 *
 * Mechanical Datum Contract v2: every procedural part honours the same local origin and axes as a real
 * normalized GLB (origin == `mate_primary`, see docs/sffwiki-3d-asset-spec.md), so the engine mounts it with the
 * very same `mountToSocket()` call. Builders that are easier to author around a centre point build in an
 * "authoring frame" and are mapped to the datum by a rigid adapter (`PROCEDURAL_DATUM_ADAPTERS`).
 */

export { PART_FINISH_OVERRIDES, type PartFinishOverride } from './procedural/materials';
export {
  SOCKET_CPU_SPEC,
  buildSocketCpuMount,
  createSocketCpuMesh,
  deriveSocketCpuFrame,
  findEmbeddedCpuDatum,
  inferCpuSocketType,
  socketCpuHeightM,
  type CpuSocketHost,
  type CpuSocketType,
} from './procedural/socketCpu';
export { buildAirflowArrows } from './procedural/airflowArrows';

export type ProceduralKind = PartCategory | 'aio_radiator';

/**
 * Builds ONE procedural instance of `item` in its datum frame. The engine decides which sockets exist and
 * how many instances a part needs (e.g. one DIMM per `socket_dimm_*`, one fan per `socket_fan_top_*`).
 * `topFan` only feeds the fans attached to a procedural AIO radiator. `finishId` is the finish of this very mount
 * as resolved by `resolveMountFinishId`:
 * pass `'default'` for a native look, e.g. a front fan. Only when omitted does the category's `partFinishes` apply.
 */
export function buildProceduralPart(
  kind: ProceduralKind,
  item: HardwareCatalogItem,
  rgbEnabled: boolean,
  partFinishes: Partial<Record<PartCategory, PartFinishId>> = {},
  topFan: HardwareCatalogItem | null = null,
  finishId?: PartFinishId
): THREE.Group {
  const ownCategory: PartCategory = kind === 'aio_radiator' ? 'cooler' : kind;
  const finishFor = (cat: PartCategory): PartFinishOverride | null => cat === ownCategory
    ? resolvePartFinishOverride(item, finishId ?? partFinishes[cat])
    : resolvePartFinishOverride(topFan, partFinishes[cat]);
  switch (kind) {
    case 'mobo':
      return buildMotherboard(item, rgbEnabled, finishFor('mobo'));
    case 'ram':
      return buildRam(item, rgbEnabled, finishFor('ram'));
    case 'gpu':
      return buildGpu(item, rgbEnabled, finishFor('gpu'));
    case 'psu':
      return buildPsu(item, finishFor('psu'));
    case 'cooler':
      return isAioCooler(item)
        ? toDatum(buildAioWaterblock(item, rgbEnabled, finishFor('cooler')), 'cooler', deriveMountInterface('cooler'))
        : buildCpuCooler(item, finishFor('cooler'));
    case 'aio_radiator':
      return toDatum(
        buildAioRadiatorStack(item, topFan, finishFor('cooler'), finishFor('fan_top'), createFanAssembly),
        'rad',
        'rad.240.v1'
      );
    case 'fan_top':
      return buildFan(item, finishFor('fan_top'), { sizeMm: 120, thicknessMm: 25 });
    case 'fan_rear':
      return buildFan(item, finishFor('fan_rear'), { sizeMm: 92, thicknessMm: 14 });
  }
}
