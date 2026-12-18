import type { HardwareCatalogItem } from '../types';
import type { TargetDimensionsMm } from './types';

export function extractTargetDimsFromPart(part: HardwareCatalogItem | null): TargetDimensionsMm {
  if (!part) return {};
  const s = part.specs;
  if (part.category === 'gpu') {
    return { widthMm: s.widthMm, heightMm: s.heightMm, depthMm: s.lengthMm };
  }
  if (part.category === 'fan_top' || part.category === 'fan_rear') {
    const sz = s.fanSizeMm ?? s.widthMm;
    return { widthMm: sz, heightMm: s.fanThicknessMm ?? s.heightMm, depthMm: sz };
  }
  return { widthMm: s.widthMm, heightMm: s.heightMm, depthMm: s.lengthMm };
}
