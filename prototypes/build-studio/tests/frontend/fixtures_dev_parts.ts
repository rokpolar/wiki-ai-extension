/**
 * Test-only stand-in parts. They were removed from the public fallback catalog
 * (`HARDWARE_CATALOG` is derived 1:1 from backend/data/sffwiki_seed.json) but several
 * engine regressions (rear-fan clearance, airflow) still need a parametric rear fan.
 * Inject them with `installDevParts()` and always `restoreCatalog()` afterwards.
 */
import { HARDWARE_CATALOG, setRuntimeCatalog } from '../../src/engine/domain/hardwareCatalog';
import type { HardwareCatalogItem } from '../../src/engine/domain/types';

export const DEV_PARTS: HardwareCatalogItem[] = [
  {
    id: 'asrock-b850i', category: 'mobo', brand: 'ASRock', name: 'B850I Lightning WiFi (간이)',
    subtitle: 'Mini-ITX · AM5 · 파라미터 간이 모델', socketId: 'socket_mobo_itx',
    mountInterface: 'mobo.atx_family.v1', modelTier: 'parametric', formFactor: 'Mini-ITX',
    specs: { widthMm: 170, heightMm: 170, formFactor: 'Mini-ITX' }, accentColor: '#a855f7',
  },
  {
    id: 'nf-a9x14-black', category: 'fan_rear', brand: 'Noctua', name: 'NF-A9x14 HS-PWM chromax.black',
    subtitle: '92×14mm 슬림 · 후면 하단 1개 장착', socketId: 'socket_fan_rear_1',
    mountInterface: 'fan.120.v1', modelTier: 'parametric',
    specs: { fanSizeMm: 92, heightMm: 14 }, accentColor: '#1f242c',
  },
  {
    id: 'dual-nf-a9x25', category: 'fan_rear', brand: 'Noctua', name: 'Dual NF-A9x25 PWM',
    subtitle: '92×25mm · 후면 2개 장착', socketId: 'socket_fan_rear_1',
    mountInterface: 'fan.120.v1', modelTier: 'parametric', fanCount: 2,
    specs: { fanSizeMm: 92, heightMm: 25 }, accentColor: '#784830',
  },
];

export function installDevParts(): void {
  setRuntimeCatalog([...HARDWARE_CATALOG, ...DEV_PARTS]);
}

export function restoreCatalog(): void {
  setRuntimeCatalog(null);
}
