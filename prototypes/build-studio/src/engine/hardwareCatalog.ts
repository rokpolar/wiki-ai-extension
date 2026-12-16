import { parts as seedParts } from '../../backend/data/sffwiki_seed.json';
import {
  FORMD_T1_LIMITS,
  LP_P8_LIMITS,
  getCaseDefinition,
  getCaseSpineLimits,
  getCaseSpineModes,
} from './caseRegistry';
import { deriveMountInterface } from './matingSystem';
import type {
  BuildSelection,
  CaseId,
  CompatibilityNotice,
  HardwareCatalogItem,
  PartCategory,
  SpineModeLimits,
  SpineSlotMode,
} from './types';

export { LP_P8_LIMITS };

/**
 * Fallback catalog. `setRuntimeCatalog()` can replace it with the backend/DB catalog.
 * Specs for parametric parts are approximate reference values, not verified datasheets.
 */
export const HARDWARE_CATALOG: HardwareCatalogItem[] = [
  ...seedParts.filter(p => ['matx-b850m', 'atx-x870e', 'tfx-500w'].includes(p.id))
    .map(p => ({ ...p, formFactor: p.specs.formFactor } as HardwareCatalogItem)),
  // ------------------------------- Motherboards -------------------------------
  {
    id: 'rog-b850i',
    category: 'mobo',
    brand: 'ASUS',
    name: 'ROG STRIX B850-I Gaming WiFi ★',
    subtitle: '실물 3D GLB · Mini-ITX · AM5 · ROG 프리즘 히트싱크',
    socketId: 'socket_mobo_itx',
    mountInterface: 'mobo.atx_family.v1',
    glbUrl: '/models/B850-I.glb',
    modelTier: 'glb',
    formFactor: 'Mini-ITX',
    specs: { widthMm: 170, heightMm: 170 },
    accentColor: '#38bdf8',
  },
  {
    id: 'asrock-b850i',
    category: 'mobo',
    brand: 'ASRock',
    name: 'B850I Lightning WiFi (간이)',
    subtitle: 'Mini-ITX · AM5 · 파라미터 간이 모델',
    socketId: 'socket_mobo_itx',
    mountInterface: 'mobo.atx_family.v1',
    modelTier: 'parametric',
    formFactor: 'Mini-ITX',
    specs: { widthMm: 170, heightMm: 170 },
    accentColor: '#a855f7',
  },
  {
    id: 'msi-b650i-edge',
    category: 'mobo',
    brand: 'MSI',
    name: 'MPG B650I Edge WiFi (간이)',
    subtitle: 'Mini-ITX · AM5 · 파라미터 간이 모델',
    socketId: 'socket_mobo_itx',
    mountInterface: 'mobo.atx_family.v1',
    modelTier: 'parametric',
    formFactor: 'Mini-ITX',
    specs: { widthMm: 170, heightMm: 170 },
    accentColor: '#ef4444',
  },
  {
    id: 'gigabyte-b850i-aorus',
    category: 'mobo',
    brand: 'Gigabyte',
    name: 'B850I AORUS Pro (간이)',
    subtitle: 'Mini-ITX · AM5 · 파라미터 간이 모델',
    socketId: 'socket_mobo_itx',
    mountInterface: 'mobo.atx_family.v1',
    modelTier: 'parametric',
    formFactor: 'Mini-ITX',
    specs: { widthMm: 170, heightMm: 170 },
    accentColor: '#f97316',
  },

  // ----------------------------------- RAM -----------------------------------
  {
    id: 'trident-z5-rgb',
    category: 'ram',
    brand: 'G.SKILL',
    name: 'Trident Z5 RGB DDR5 (16GB×2) ★',
    subtitle: '실물 3D GLB · 높이 44mm · 블랙 아노다이징 RGB',
    socketId: 'socket_ram_ddr5',
    mountInterface: 'dimm.ddr5.v1',
    glbUrl: '/models/TridentZ5.glb',
    modelTier: 'glb',
    specs: { lengthMm: 133.4, heightMm: 44 },
    accentColor: '#38bdf8',
  },
  {
    id: 'trident-z5-royal-silver',
    category: 'ram',
    brand: 'G.SKILL',
    name: 'Trident Z5 Royal Silver DDR5-7200 CL34 (16GB×2)',
    wikiTitle: 'G.SKILL Trident Z5 Royal DDR5',
    subtitle: 'F5-7200J3445G16X2-TR5S · 34-45-45-115 · 1.40V · Intel XMP 3.0 · 44mm',
    modelTier: 'glb',
    socketId: 'socket_ram_ddr5',
    mountInterface: 'dimm.ddr5.v1',
    specs: {'lengthMm': 135, 'heightMm': 44},
    accentColor: '#6de9ff',
    glbUrl: '/models/Trident-Z5-Royal-Silver.glb',
  },
  {
    id: 'tcreate-expert-black',
    category: 'ram',
    brand: 'TeamGroup',
    name: 'T-CREATE EXPERT DDR5 Black (16GB×2) ★',
    subtitle: '실물 3D GLB · 높이 32mm · 초저상 아노다이징 블랙 방열판',
    socketId: 'socket_ram_ddr5',
    mountInterface: 'dimm.ddr5.v1',
    glbUrl: '/models/TCreate-Black.glb',
    modelTier: 'glb',
    specs: { lengthMm: 133, heightMm: 32 },
    accentColor: '#d4b886',
  },
  {
    id: 'tcreate-expert-white',
    category: 'ram',
    brand: 'TeamGroup',
    name: 'T-CREATE EXPERT DDR5 White (16GB×2) ★',
    subtitle: '실물 3D GLB · 높이 32mm · 초저상 아노다이징 화이트 방열판',
    socketId: 'socket_ram_ddr5',
    mountInterface: 'dimm.ddr5.v1',
    glbUrl: '/models/TCreate-White.glb',
    modelTier: 'glb',
    specs: { lengthMm: 133, heightMm: 32 },
    accentColor: '#e2e8f0',
  },
  {
    id: 'ripjaws-s5-lp',
    category: 'ram',
    brand: 'G.SKILL',
    name: 'Ripjaws S5 DDR5 Low Profile (간이)',
    subtitle: '높이 33mm · 로우프로파일 · 파라미터 간이 모델',
    socketId: 'socket_ram_ddr5',
    mountInterface: 'dimm.ddr5.v1',
    modelTier: 'parametric',
    specs: { lengthMm: 133.4, heightMm: 33 },
    accentColor: '#64748b',
  },
  {
    id: 'vengeance-ddr5-white',
    category: 'ram',
    brand: 'Corsair',
    name: 'Vengeance DDR5 White (간이)',
    subtitle: '높이 35mm · 화이트 방열판 · 파라미터 간이 모델',
    socketId: 'socket_ram_ddr5',
    mountInterface: 'dimm.ddr5.v1',
    modelTier: 'parametric',
    specs: { lengthMm: 133.4, heightMm: 35 },
    accentColor: '#e2e8f0',
  },

  // ----------------------------------- GPUs ----------------------------------
  {
    id: 'rtx-5090-fe',
    category: 'gpu',
    brand: 'NVIDIA',
    name: 'GeForce RTX 5090 Founders Edition ★',
    subtitle: '실물 3D GLB · 304mm · 2.0슬롯 · PCIe 5.0 슬롯 직결',
    socketId: 'socket_gpu_pcie',
    mountInterface: 'pcie.x16.v1',
    glbUrl: '/models/RTX5090FE.glb',
    modelTier: 'glb',
    tdpW: 575,
    recommendedPsuW: 1000,
    fanCount: 2,
    specs: { lengthMm: 304, widthMm: 137, heightMm: 40, slots: 2.0 },
    accentColor: '#e2e8f0',
  },
  {
    id: 'rtx-4000-sff-ada',
    category: 'gpu',
    brand: 'NVIDIA',
    name: 'RTX 4000 SFF Ada Generation',
    subtitle: '20GB GDDR6 ECC · 로우 프로파일 · 2슬롯 · 70W · Mini DisplayPort 1.4a × 4',
    modelTier: 'glb',
    socketId: 'socket_gpu_pcie',
    mountInterface: 'pcie.x16.v1',
    specs: { lengthMm: 167.64, widthMm: 68.58, heightMm: 40, slots: 2, tdpW: 70 },
    accentColor: '#76b900',
    glbUrl: '/models/RTX-4000-SFF-Ada.glb',
    wikiTitle: 'NVIDIA RTX 4000 SFF Ada Generation',
    tdpW: 70,
    fanCount: 1,
  },
  {
    id: 'radeon-pro-w7500',
    category: 'gpu',
    brand: 'AMD',
    name: 'Radeon PRO W7500',
    subtitle: '8GB GDDR6 · 싱글 슬롯 · 70W · DisplayPort 2.1 × 4',
    modelTier: 'glb',
    socketId: 'socket_gpu_pcie',
    mountInterface: 'pcie.x16.v1',
    specs: { lengthMm: 216, widthMm: 111.15, heightMm: 20, slots: 1, tdpW: 70, recommendedPsuW: 450 },
    accentColor: '#bf4136',
    glbUrl: '/models/Radeon-PRO-W7500.glb',
    wikiTitle: 'AMD Radeon PRO W7500',
    wikiAliases: ['Radeon PRO W7500'],
    tdpW: 70,
    recommendedPsuW: 450,
    fanCount: 1,
  },
  {
    id: 'msi-rtx-5080-inspire-3x-oc',
    category: 'gpu',
    brand: 'MSI',
    name: 'GeForce RTX 5080 16G INSPIRE 3X OC',
    subtitle: '16GB GDDR7 · 288mm · 2.5슬롯 · 360W · 16핀 × 1',
    modelTier: 'glb',
    socketId: 'socket_gpu_pcie',
    mountInterface: 'pcie.x16.v1',
    specs: { lengthMm: 288, widthMm: 112, heightMm: 50, slots: 2.5, tdpW: 360, recommendedPsuW: 850 },
    accentColor: '#d2bba1',
    glbUrl: '/models/MSI-RTX-5080-INSPIRE-3X-OC.glb',
    wikiTitle: 'MSI GeForce RTX5080 16G INSPIRE 3X OC',
    wikiAliases: ['MSI GeForce RTX 5080 16G INSPIRE 3X OC', 'G5080-16I3C'],
    tdpW: 360,
    recommendedPsuW: 850,
    fanCount: 3,
  },
  {
    id: 'rtx-5080-fe',
    category: 'gpu',
    brand: 'NVIDIA',
    name: 'GeForce RTX 5080 Founders Edition (간이)',
    subtitle: '304mm · 2.0슬롯 · 파라미터 간이 모델',
    socketId: 'socket_gpu_pcie',
    mountInterface: 'pcie.x16.v1',
    modelTier: 'parametric',
    tdpW: 360,
    recommendedPsuW: 850,
    fanCount: 2,
    specs: { lengthMm: 304, widthMm: 137, heightMm: 40, slots: 2.0 },
    accentColor: '#e2e8f0',
  },
  {
    id: 'proart-4080s',
    category: 'gpu',
    brand: 'ASUS',
    name: 'ProArt RTX 4080 SUPER OC',
    subtitle: '300mm · 2.5슬롯 · 실물 3D GLB',
    socketId: 'socket_gpu_pcie',
    mountInterface: 'gpu.pcie.v1',
    modelTier: 'glb',
    glbUrl: '/models/ProArt-RTX-4080-SUPER.glb',
    tdpW: 320,
    recommendedPsuW: 750,
    fanCount: 3,
    specs: { lengthMm: 300, widthMm: 120, heightMm: 50, slots: 2.5 },
    accentColor: '#d4a359',
  },
  {
    id: 'inno3d-5070ti-x3',
    category: 'gpu',
    brand: 'Inno3D',
    name: 'RTX 5070 Ti X3 (간이·대략치)',
    subtitle: '300mm · 2.0슬롯 · 트리플 팬 · 파라미터 간이 모델',
    socketId: 'socket_gpu_pcie',
    mountInterface: 'pcie.x16.v1',
    modelTier: 'parametric',
    tdpW: 300,
    recommendedPsuW: 750,
    fanCount: 3,
    specs: { lengthMm: 300, widthMm: 120, heightMm: 40, slots: 2.0 },
    accentColor: '#22c55e',
  },
  {
    id: 'custom-5080-320',
    category: 'gpu',
    brand: 'Custom AIB',
    name: 'RTX 5080 Gaming OC (320mm 경고 테스트)',
    subtitle: '320mm · 3.0슬롯 · 길이 초과 경고 테스트용',
    socketId: 'socket_gpu_pcie',
    mountInterface: 'pcie.x16.v1',
    modelTier: 'parametric',
    tdpW: 360,
    recommendedPsuW: 850,
    fanCount: 3,
    specs: { lengthMm: 320, widthMm: 136, heightMm: 60, slots: 3.0 },
    accentColor: '#f97316',
  },
  {
    id: 'rog-astral-5090',
    category: 'gpu',
    brand: 'ASUS',
    name: 'ROG Astral GeForce RTX 5090 32GB GDDR7 OC Edition',
    subtitle: '357.6mm · 3.8슬롯 · 쿼드 팬 · 16핀 × 1',
    modelTier: 'glb',
    socketId: 'socket_gpu_pcie',
    mountInterface: 'pcie.x16.v1',
    specs: { lengthMm: 357.6, widthMm: 149.3, heightMm: 76, slots: 3.8, tdpW: 575, recommendedPsuW: 1000 },
    accentColor: '#795aff',
    glbUrl: '/models/ROG-Astral-RTX-5090-OC.glb',
    wikiTitle: 'ASUS ROG Astral GeForce RTX 5090 32GB GDDR7 OC Edition',
    wikiAliases: ['ROG-ASTRAL-RTX5090-O32G-GAMING', 'ASUS ROG Astral RTX 5090 OC'],
    defaultLed: { zone: 'strip', hex: '#795aff', mode: 'argb' },
    tdpW: 575,
    recommendedPsuW: 1000,
    fanCount: 4,
  },

  // ----------------------------------- PSUs ----------------------------------
  {
    id: 'sf1000',
    category: 'psu',
    brand: 'Corsair',
    name: 'SF1000 Platinum (2024) ★',
    subtitle: '실물 3D GLB · SFX · 1000W · 삼각 타공 그릴',
    socketId: 'socket_psu_sfx',
    mountInterface: 'psu.sfx.v1',
    glbUrl: '/models/SF1000.glb',
    modelTier: 'glb',
    formFactor: 'SFX',
    specs: { lengthMm: 100, widthMm: 125, heightMm: 63.5, wattage: 1000 },
    accentColor: '#facc15',
  },
  {
    id: 'sf850',
    category: 'psu',
    brand: 'Corsair',
    name: 'SF850 Platinum (간이)',
    subtitle: 'SFX · 850W · 파라미터 간이 모델',
    socketId: 'socket_psu_sfx',
    mountInterface: 'psu.sfx.v1',
    modelTier: 'parametric',
    formFactor: 'SFX',
    specs: { lengthMm: 100, widthMm: 125, heightMm: 63.5, wattage: 850 },
    accentColor: '#facc15',
  },
  {
    id: 'sf750-silver',
    category: 'psu',
    brand: 'Corsair',
    name: 'SF750 Platinum Special (간이)',
    subtitle: 'SFX · 750W · 파라미터 간이 모델',
    socketId: 'socket_psu_sfx',
    mountInterface: 'psu.sfx.v1',
    modelTier: 'parametric',
    formFactor: 'SFX',
    specs: { lengthMm: 100, widthMm: 125, heightMm: 63.5, wattage: 750 },
    accentColor: '#94a3b8',
  },
  {
    id: 'enhance-enp-7660l',
    category: 'psu',
    brand: 'Enhance',
    name: 'ENP-7660L',
    wikiTitle: 'Enhance ENP-7660L',
    subtitle: 'Flex ATX · 600W · 165mm · UENORTH 풀모듈러',
    modelTier: 'glb',
    socketId: 'socket_psu_sfx',
    mountInterface: 'psu.flex_atx.v1',
    specs: {'lengthMm': 165, 'widthMm': 81.5, 'heightMm': 40.5, 'wattage': 600, 'formFactor': 'Flex ATX'},
    accentColor: '#83848b',
    glbUrl: '/models/Enhance-ENP-7660L.glb',
    formFactor: 'Flex ATX',
  },
  {
    id: 'seasonic-focus-gx-750',
    category: 'psu',
    brand: 'Seasonic',
    name: 'FOCUS GX-750 (2024)',
    wikiTitle: 'Seasonic FOCUS GX-750 (2024)',
    subtitle: 'ATX 3.1 · 750W · 140mm · 80 PLUS Gold · 12V-2×6',
    modelTier: 'glb',
    socketId: 'socket_psu_sfx',
    mountInterface: 'psu.atx.v1',
    specs: {'lengthMm': 140, 'widthMm': 150, 'heightMm': 86, 'wattage': 750, 'formFactor': 'ATX'},
    accentColor: '#919398',
    glbUrl: '/models/Seasonic-Focus-GX-750.glb',
    formFactor: 'ATX',
  },
  {
    id: 'seasonic-focus-gx-850',
    category: 'psu',
    brand: 'Seasonic',
    name: 'FOCUS GX-850 (2024)',
    wikiTitle: 'Seasonic FOCUS GX-850 (2024)',
    subtitle: 'ATX 3.1 · 850W · 140mm · 80 PLUS Gold · 12V-2×6',
    modelTier: 'glb',
    socketId: 'socket_psu_sfx',
    mountInterface: 'psu.atx.v1',
    specs: {'lengthMm': 140, 'widthMm': 150, 'heightMm': 86, 'wattage': 850, 'formFactor': 'ATX'},
    accentColor: '#919398',
    glbUrl: '/models/Seasonic-Focus-GX-850.glb',
    formFactor: 'ATX',
  },
  {
    id: 'seasonic-focus-gx-1000',
    category: 'psu',
    brand: 'Seasonic',
    name: 'FOCUS GX-1000 (2024)',
    wikiTitle: 'Seasonic FOCUS GX-1000 (2024)',
    subtitle: 'ATX 3.1 · 1000W · 140mm · 80 PLUS Gold · 12V-2×6',
    modelTier: 'glb',
    socketId: 'socket_psu_sfx',
    mountInterface: 'psu.atx.v1',
    specs: {'lengthMm': 140, 'widthMm': 150, 'heightMm': 86, 'wattage': 1000, 'formFactor': 'ATX'},
    accentColor: '#919398',
    glbUrl: '/models/Seasonic-Focus-GX-1000.glb',
    formFactor: 'ATX',
  },
  {
    id: 'loki-1000-sfxl',
    category: 'psu',
    brand: 'ASUS',
    name: 'ROG Loki SFX-L 1000W Platinum ★',
    subtitle: '실물 3D GLB · SFX-L · 1000W · 125mm · ARGB 팬 & 브러시드 그릴',
    socketId: 'socket_psu_sfx',
    mountInterface: 'psu.sfx.v1',
    glbUrl: '/models/ROG-Loki-1000W.glb',
    modelTier: 'glb',
    formFactor: 'SFX-L',
    specs: { lengthMm: 125, widthMm: 125, heightMm: 63.5, wattage: 1000 },
    accentColor: '#12eafb',
  },

  // ------------------------------- CPU Coolers -------------------------------
  {
    id: 'nh-l9a-am5',
    category: 'cooler',
    brand: 'Noctua',
    name: 'NH-L9a-AM5 chromax.black',
    subtitle: '높이 37mm · 92mm 슬림 팬 · 로우프로파일',
    socketId: 'socket_cooler_cpu',
    mountInterface: 'cooler.am5.v1',
    modelTier: 'glb',
    glbUrl: '/models/NH-L9a-AM5-chromax-black.glb',
    coolerStyle: 'low-profile',
    fanCount: 1,
    specs: { widthMm: 95, lengthMm: 92, heightMm: 37, fanSizeMm: 92 },
    accentColor: '#2a2724',
  },
  {
    id: 'axp90-x47-cu',
    category: 'cooler',
    brand: 'Thermalright',
    name: 'AXP90-X47 Full Copper ★',
    subtitle: '실물 3D GLB · 높이 47mm · 풀구리 54핀 로우프로파일',
    socketId: 'socket_cooler_cpu',
    mountInterface: 'cooler.cpu.v1',
    glbUrl: '/models/AXP90-X47.glb',
    modelTier: 'glb',
    coolerStyle: 'low-profile',
    fanCount: 1,
    specs: { widthMm: 95, lengthMm: 94.5, heightMm: 47, fanSizeMm: 92 },
    accentColor: '#c87242',
  },
  {
    id: 'axp90-x53-black',
    category: 'cooler',
    brand: 'Thermalright',
    name: 'AXP90-X53 Black',
    subtitle: '높이 53mm · 블랙 로우프로파일',
    socketId: 'socket_cooler_cpu',
    mountInterface: 'cooler.am5.v1',
    modelTier: 'glb',
    glbUrl: '/models/AXP90-X53-Black.glb',
    coolerStyle: 'low-profile',
    fanCount: 1,
    specs: { widthMm: 95, lengthMm: 95, heightMm: 53, fanSizeMm: 92 },
    accentColor: '#1e242d',
  },
  {
    id: 'nh-l12s',
    category: 'cooler',
    brand: 'Noctua',
    name: 'NH-L12S',
    subtitle: '높이 70mm · 120mm 슬림 팬 · 로우프로파일',
    socketId: 'socket_cooler_cpu',
    mountInterface: 'cooler.cpu.v1',
    modelTier: 'parametric',
    coolerStyle: 'low-profile',
    fanCount: 1,
    specs: { widthMm: 128, lengthMm: 128, heightMm: 70, fanSizeMm: 120 },
    accentColor: '#7c5338',
  },
  {
    id: 'pa120-mini',
    category: 'cooler',
    brand: 'Thermalright',
    name: 'Peerless Assassin 120 Mini Black ★',
    subtitle: '실물 3D GLB · 높이 135mm · 듀얼 타워 6히트파이프',
    socketId: 'socket_cooler_cpu',
    mountInterface: 'cooler.cpu.v1',
    glbUrl: '/models/PA120.glb',
    modelTier: 'glb',
    coolerStyle: 'tower',
    fanCount: 1,
    specs: { widthMm: 125, lengthMm: 110, heightMm: 135 },
    accentColor: '#1e242d',
  },
  {
    id: 'nh-d12l',
    category: 'cooler',
    brand: 'Noctua',
    name: 'NH-D12L chromax.black',
    subtitle: '145mm · 비대칭 듀얼 타워 · NF-A12x25r PWM',
    modelTier: 'glb',
    socketId: 'socket_cooler_cpu',
    mountInterface: 'cooler.cpu.v1',
    specs: { widthMm: 125, lengthMm: 113, heightMm: 145, coolerStyle: 'tower' },
    accentColor: '#343438',
    glbUrl: '/models/NH-D12L-chromax-black.glb',
    wikiTitle: 'Noctua NH-D12L chromax.black',
    coolerStyle: 'tower',
    fanCount: 1,
  },
  {
    id: 'cm-atmos-240',
    category: 'cooler',
    brand: 'Cooler Master',
    name: 'MasterLiquid 240 Atmos Black (AIO) ★',
    subtitle: '240mm 수랭 · 펌프 53.15mm · 라디에이터 27.2mm · ARGB 팬 2개',
    modelTier: 'glb',
    socketId: 'socket_cooler_cpu',
    mountInterface: 'cooler.cpu.v1',
    specs: { widthMm: 84.9, lengthMm: 81, heightMm: 53.15, radiatorSizeMm: 240, radiatorThicknessMm: 27.2, tdpW: 250, coolerStyle: 'aio' },
    accentColor: '#38bdf8',
    glbUrl: '/models/Atmos240-Black-Block.glb',
    radiatorGlbUrl: '/models/Atmos240-Black-Rad.glb',
    wikiTitle: 'Cooler Master MasterLiquid 240 Atmos',
    wikiAliases: ['MasterLiquid 240 Atmos', 'MasterLiquid 240 Atmos Black'],
    defaultLed: { zone: 'pump', hex: '#38bdf8', mode: 'argb' },
    coolerStyle: 'aio',
    fanCount: 2,
    tdpW: 250,
  },
  {
    id: 'cm-atmos-240-white',
    category: 'cooler',
    brand: 'Cooler Master',
    name: 'MasterLiquid 240 Atmos White (AIO) ★',
    subtitle: '240mm 수랭 · 펌프 53.15mm · 라디에이터 27.2mm · ARGB 팬 2개',
    modelTier: 'glb',
    socketId: 'socket_cooler_cpu',
    mountInterface: 'cooler.cpu.v1',
    specs: { widthMm: 84.9, lengthMm: 81, heightMm: 53.15, radiatorSizeMm: 240, radiatorThicknessMm: 27.2, tdpW: 250, coolerStyle: 'aio' },
    accentColor: '#e2e8f0',
    glbUrl: '/models/Atmos240-White-Block.glb',
    radiatorGlbUrl: '/models/Atmos240-White-Rad.glb',
    wikiTitle: 'Cooler Master MasterLiquid 240 Atmos White',
    wikiAliases: ['MasterLiquid 240 Atmos White'],
    defaultLed: { zone: 'pump', hex: '#38bdf8', mode: 'argb' },
    coolerStyle: 'aio',
    fanCount: 2,
    tdpW: 250,
  },
  {
    id: 'phanteks-glacier-240',
    category: 'cooler',
    brand: 'Phanteks',
    name: 'Glacier One 240M25 (초저상 펌프 AIO)',
    subtitle: '240mm 일체형 수랭 · 펌프 41mm · 라디 27mm (T1 3.25슬롯 가능)',
    socketId: 'socket_cooler_cpu',
    mountInterface: 'cooler.cpu.v1',
    modelTier: 'parametric',
    coolerStyle: 'aio',
    tdpW: 240,
    specs: {
      widthMm: 78,
      lengthMm: 78,
      heightMm: 41,
      radiatorSizeMm: 240,
      radiatorThicknessMm: 27,
      coolerStyle: 'aio',
    },
    accentColor: '#94a3b8',
  },
  {
    id: 'arctic-lf3-240',
    category: 'cooler',
    brand: 'ARCTIC',
    name: 'Liquid Freezer III 240 (38mm 두꺼운 라디 테스트)',
    subtitle: '240mm 일체형 수랭 · 펌프 68.5mm · 라디 38mm (스택 초과 테스트)',
    socketId: 'socket_cooler_cpu',
    mountInterface: 'cooler.cpu.v1',
    modelTier: 'parametric',
    coolerStyle: 'aio',
    tdpW: 280,
    specs: {
      widthMm: 91,
      lengthMm: 91,
      heightMm: 68.5,
      radiatorSizeMm: 240,
      radiatorThicknessMm: 38,
      coolerStyle: 'aio',
    },
    accentColor: '#60a5fa',
  },
  {
    id: 'ek-nucleus-120',
    category: 'cooler',
    brand: 'EKWB',
    name: 'EK-Nucleus AIO CR120 (120mm AIO)',
    subtitle: '120mm 일체형 수랭 · 펌프 52mm · 라디 27mm (LP-P8 상단 호환)',
    socketId: 'socket_cooler_cpu',
    mountInterface: 'cooler.cpu.v1',
    modelTier: 'parametric',
    coolerStyle: 'aio',
    tdpW: 180,
    specs: {
      widthMm: 82,
      lengthMm: 82,
      heightMm: 52,
      radiatorSizeMm: 120,
      radiatorThicknessMm: 27,
      coolerStyle: 'aio',
    },
    accentColor: '#f97316',
  },

  // --------------------------------- Top Fans ---------------------------------
  {
    id: 'nf-a12x25-black',
    category: 'fan_top',
    brand: 'Noctua',
    name: 'NF-A12x25 PWM chromax.black',
    subtitle: '120×25mm · 상단 배기/흡기',
    socketId: 'socket_fan_top_1',
    mountInterface: 'fan.120.v1',
    modelTier: 'parametric',
    specs: { fanSizeMm: 120, heightMm: 25 },
    accentColor: '#1f242c',
  },
  {
    id: 'nf-a12x25-brown',
    category: 'fan_top',
    brand: 'Noctua',
    name: 'NF-A12x25 PWM (Classic Brown) ★',
    subtitle: '실물 3D GLB · 120×25mm · 녹투아 브라운 스테록스 9블레이드',
    socketId: 'socket_fan_top_1',
    mountInterface: 'fan.120.v1',
    glbUrl: '/models/NF-A12x25.glb',
    modelTier: 'glb',
    specs: { fanSizeMm: 120, heightMm: 25 },
    accentColor: '#784830',
  },
  {
    id: 'nf-a12x15-slim',
    category: 'fan_top',
    brand: 'Noctua',
    name: 'NF-A12x15 PWM chromax.black (슬림)',
    subtitle: '120×15mm · 슬림 팬',
    socketId: 'socket_fan_top_1',
    mountInterface: 'fan.120.v1',
    modelTier: 'glb',
    glbUrl: '/models/NF-A12x15-chromax-black.glb',
    specs: { fanSizeMm: 120, heightMm: 15 },
    accentColor: '#1f242c',
  },
  {
    id: 'phanteks-t30',
    category: 'fan_top',
    brand: 'Phanteks',
    name: 'T30-120 (30mm 두께 테스트)',
    subtitle: '120×30mm · 두꺼운 고정압 팬 · 두께 경고 테스트용',
    socketId: 'socket_fan_top_1',
    mountInterface: 'fan.120.v1',
    modelTier: 'glb',
    glbUrl: '/models/Phanteks-T30-120.glb',
    specs: { fanSizeMm: 120, heightMm: 30 },
    accentColor: '#e2e8f0',
  },
  {
    id: 'nf-a14x25',
    category: 'fan_top',
    brand: 'Noctua',
    name: 'NF-A14x25 G2 (140mm)',
    subtitle: '140×25mm · 보드 상단 여유 확인 필요',
    socketId: 'socket_fan_top_1',
    mountInterface: 'fan.140.v1',
    modelTier: 'glb',
    glbUrl: '/models/NF-A14x25-G2.glb',
    specs: { fanSizeMm: 140, heightMm: 25 },
    accentColor: '#784830',
  },

  // --------------------------------- Rear Fans --------------------------------
  {
    id: 'nf-a9x14-black',
    category: 'fan_rear',
    brand: 'Noctua',
    name: 'NF-A9x14 HS-PWM chromax.black',
    subtitle: '92×14mm 슬림 · 후면 하단 1개 장착',
    socketId: 'socket_fan_rear_1',
    mountInterface: 'fan.120.v1',
    modelTier: 'parametric',
    specs: { fanSizeMm: 92, heightMm: 14 },
    accentColor: '#1f242c',
  },
  {
    id: 'dual-nf-a9x25',
    category: 'fan_rear',
    brand: 'Noctua',
    name: 'Dual NF-A9x25 PWM (92×25mm ×2)',
    subtitle: '92×25mm 듀얼 · 상단 레일 간섭 경고 테스트',
    socketId: 'socket_fan_rear_1',
    mountInterface: 'fan.120.v1',
    modelTier: 'parametric',
    specs: { fanSizeMm: 92, heightMm: 25 },
    accentColor: '#784830',
  },
];

export const CATEGORY_LABELS: Record<PartCategory, string> = {
  mobo: '메인보드',
  ram: '메모리 (RAM)',
  gpu: '그래픽카드',
  psu: '파워 (PSU)',
  cooler: 'CPU 쿨러',
  fan_top: '상단 팬',
  fan_rear: '후면 팬',
};

let runtimeCatalog: HardwareCatalogItem[] | null = null;

/** Replace the active catalog (e.g. with backend/DB items). Pass null or [] to restore the fallback. */
export function setRuntimeCatalog(items: HardwareCatalogItem[] | null): void {
  if (!items || items.length === 0) {
    runtimeCatalog = null;
    return;
  }
  runtimeCatalog = items.map((raw) => ({
    ...raw,
    coolerStyle: raw.coolerStyle ?? raw.specs?.coolerStyle,
    formFactor: raw.formFactor ?? raw.specs?.formFactor,
    tdpW: raw.tdpW ?? raw.specs?.tdpW,
    recommendedPsuW: raw.recommendedPsuW ?? raw.specs?.recommendedPsuW,
  }));
}

export function getCatalogItems(): HardwareCatalogItem[] {
  return runtimeCatalog ?? HARDWARE_CATALOG;
}

export function getCatalogItem(id: string | null): HardwareCatalogItem | null {
  if (!id) return null;
  return getCatalogItems().find((item) => item.id === id) ?? null;
}

export function getItemsByCategory(category: PartCategory): HardwareCatalogItem[] {
  return getCatalogItems().filter((item) => item.category === category);
}

function gpuThicknessMm(item: HardwareCatalogItem): number | undefined {
  if (item.specs.heightMm) return item.specs.heightMm;
  if (item.specs.slots) return item.specs.slots * FORMD_T1_LIMITS.mmPerSlot;
  return undefined;
}

/** Spine modes (ascending) where `ok(limits)` holds, or [] */
function spineModesWhere(
  ok: (limits: SpineModeLimits) => boolean
): SpineSlotMode[] {
  return getCaseSpineModes('formd-t1').filter(ok).map((limits) => limits.mode);
}

function spineSuggestion(modes: SpineSlotMode[], what: string): string {
  if (modes.length === 0) return `${what}: 어떤 스파인 위치에서도 장착 불가`;
  const lo = modes[0];
  const hi = modes[modes.length - 1];
  return lo === hi
    ? `${what}: 스파인 ${lo.toFixed(2)}슬롯으로 이동하면 장착 가능`
    : `${what}: 스파인 ${lo.toFixed(2)}~${hi.toFixed(2)}슬롯 범위에서 장착 가능`;
}

/**
 * SFFWiki DB-spec based reference compatibility check (not 3D mesh collision).
 * LP-P8 keeps the Phase 1 rules; FormD T1 adds spine-slot-dependent GPU/cooler/RAM envelopes
 * (derived estimates, see caseRegistry.ts) with spine position suggestions.
 */
export function evaluateCompatibility(
  selection: BuildSelection,
  caseId: CaseId = 'lp-p8',
  spineSlotMode: SpineSlotMode = 3.0
): CompatibilityNotice[] {
  const notices = caseId === 'formd-t1'
    ? evaluateT1(selection, spineSlotMode)
    : evaluateDirect(selection, caseId);
  const board = getCatalogItem(selection.mobo);
  const ff = board?.formFactor ?? board?.specs.formFactor;
  if (ff === 'ATX' || (ff === 'Micro-ATX' && caseId !== 'ncase-m2-round')) {
    notices.push({ level: 'warn', message: ff + ' 메인보드 미지원 · ' + getCaseDefinition(caseId).name });
  }
  return notices;
}

function psuNotices(selection: BuildSelection, notices: CompatibilityNotice[], caseId: CaseId): void {
  const psu = getCatalogItem(selection.psu);
  if (!psu) return;
  const wattage = psu.specs.wattage ?? 0;
  const ff = psu.formFactor ?? 'SFX';
  const caseDef = getCaseDefinition(caseId);
  const supported = caseDef.summary.psuFormFactors;
  const mountInterface = psu.mountInterface ?? deriveMountInterface('psu', ff);
  const accepted = caseDef.summary.psuInterfaces;
  if (accepted && accepted.length > 0 && !accepted.includes(mountInterface)) {
    // Mechanical Datum Contract v2: no `socket_psu_*` of this case accepts the part's interface -> it is not mounted.
    notices.push({
      level: 'warn',
      message: `${ff} 파워(${mountInterface})는 ${caseDef.name}의 PSU 소켓(${accepted.join(', ')})과 인터페이스가 맞지 않아 장착되지 않습니다`,
    });
  } else if (!supported.includes(ff)) {
    notices.push({
      level: 'warn',
      message: `${ff} 파워는 ${caseDef.name} 미지원 (지원: ${supported.join(', ')})`,
    });
  } else {
    notices.push({ level: 'ok', message: `${ff} 파워 장착 가능 (${wattage ? `${wattage}W` : '용량 미상'})` });
  }
  const gpu = getCatalogItem(selection.gpu);
  if (gpu?.recommendedPsuW && wattage && wattage < gpu.recommendedPsuW) {
    notices.push({
      level: 'warn',
      message: `파워 ${wattage}W < ${gpu.name.replace(' ★', '')} 권장 ${gpu.recommendedPsuW}W`,
    });
  }
}

function aioRadiatorNotices(
  selection: BuildSelection,
  notices: CompatibilityNotice[],
  caseId: CaseId
): void {
  const cooler = getCatalogItem(selection.cooler);
  if (!cooler || (cooler.coolerStyle ?? cooler.specs.coolerStyle) !== 'aio') return;

  const caseDef = getCaseDefinition(caseId);
  const supported = caseDef.summary.radSupportMm ?? [];
  const atmos = cooler.radiatorGlbUrl?.includes('Atmos240');
  const splitFans = caseId === 'formd-t1' && atmos;
  const customSide = caseId === 'lp-p8' && atmos;
  const maxStack = splitFans ? 39.4 : customSide ? 62.2 : caseDef.summary.maxRadiatorStackMm;
  const radSize =
    cooler.specs.radiatorSizeMm != null ? Math.round(cooler.specs.radiatorSizeMm) : null;
  const radThk = cooler.specs.radiatorThicknessMm ?? 27;
  const radNote = cooler.specs.radiatorThicknessMm == null ? '가정 27' : `${radThk}`;

  if (radSize === null) {
    const supStr = supported.length > 0 ? supported.map((r) => `${r}mm`).join('/') : '케이스 사양';
    notices.push({
      level: 'info',
      message: `AIO 라디에이터 규격 스펙 미상 (${caseDef.name} 지원: ${supStr} 확인 필요)`,
    });
  } else if (customSide) {
    notices.push({
      level: 'warn',
      message: 'LP-P8 기본 상단은 120mm 전용입니다. 240mm 구성은 측면 레일과 SFX 브래킷 위치 변경이 필요합니다.',
    });
  } else if (supported.length > 0 && !supported.includes(radSize)) {
    notices.push({
      level: 'warn',
      message: `${radSize}mm 라디에이터는 ${caseDef.name}에서 미지원 (지원: ${supported.map((r) => `${r}mm`).join('/')})`,
    });
  } else if (supported.length > 0) {
    notices.push({
      level: 'ok',
      message: `${radSize}mm 라디에이터 ${caseDef.name} 장착 규격 일치`,
    });
  }

  const topFan = getCatalogItem(selection.fan_top);
  if (splitFans) notices.push({
    level: 'warn',
    message: 'T1 역방향 장착은 보드 쪽 12mm 슬림 팬과 전원 쪽 25mm 팬이 필요합니다. 기본 팬 두 개는 장착할 수 없습니다.',
  });
  const fanThk = splitFans ? 12 : topFan
    ? topFan.specs.fanThicknessMm ?? topFan.specs.heightMm ?? 25
    : caseId === 'formd-t1'
      ? 15
      : 25;
  if (radSize !== null && topFan?.specs.fanSizeMm) {
    const expectedFan = radSize === 140 || radSize === 280 || radSize === 420 ? 140 : 120;
    if (Math.round(topFan.specs.fanSizeMm) !== expectedFan) {
      notices.push({
        level: 'warn',
        message: `${radSize}mm 라디에이터에는 ${expectedFan}mm 팬이 필요합니다 (현재 선택: ${topFan.specs.fanSizeMm}mm)`,
      });
    }
  }

  if (maxStack != null) {
    const total = radThk + fanThk;
    if (total > maxStack) {
      const hint =
        fanThk > 15
          ? '15mm 슬림 팬(NF-A12x15 등) 또는 20mm 슬림 라디에이터 권장'
          : '20mm 초슬림 라디에이터(TX240 등) 필요';
      notices.push({
        level: 'warn',
        message: `AIO 라디+팬 총 두께 ${Number((total - maxStack).toFixed(1))}mm 초과 (라디 ${radNote}mm + 팬 ${fanThk}mm = ${total}mm > ${caseDef.name} 한도 ${maxStack}mm · ${hint})`,
      });
    } else {
      notices.push({
        level: 'ok',
        message: `AIO 라디+팬 스택 여유 ${Number((maxStack - total).toFixed(1))}mm (${radNote}+${fanThk} / ${maxStack}mm)`,
      });
    }
  }
}

function evaluateDirect(selection: BuildSelection, caseId: CaseId): CompatibilityNotice[] {
  const limits = getCaseDefinition(caseId).summary;
  const notices: CompatibilityNotice[] = [];

  const cooler = getCatalogItem(selection.cooler);
  const isAio = Boolean(cooler && (cooler.coolerStyle ?? cooler.specs.coolerStyle) === 'aio');
  if (cooler?.specs.heightMm) {
    const diff = Number((limits.maxCoolerHeightMm - cooler.specs.heightMm).toFixed(2));
    const prefix = isAio ? 'AIO 펌프 높이' : 'CPU 쿨러';
    if (diff < 0) {
      notices.push({
        level: 'warn',
        message: `${prefix} ${Math.abs(diff)}mm 초과 (지원 ${limits.maxCoolerHeightMm}mm / 선택 ${cooler.specs.heightMm}mm)`,
      });
    } else {
      notices.push({
        level: 'ok',
        message: `${prefix} 여유 ${diff}mm (${cooler.specs.heightMm} / ${limits.maxCoolerHeightMm}mm)`,
      });
    }
  } else if (isAio) {
    notices.push({
      level: 'info',
      message: `AIO 펌프 높이 스펙 미상 (3D는 52mm 가정 · 지원 ${limits.maxCoolerHeightMm}mm 확인 필요)`,
    });
  }
  aioRadiatorNotices(selection, notices, caseId);

  const gpu = getCatalogItem(selection.gpu);
  if (gpu?.specs.lengthMm) {
    const diff = limits.maxGpuLengthMm - gpu.specs.lengthMm;
    if (diff < 0) {
      notices.push({
        level: 'warn',
        message: `GPU 길이 ${Math.abs(diff)}mm 초과 (지원 ${limits.maxGpuLengthMm}mm / 선택 ${gpu.specs.lengthMm}mm)`,
      });
    } else if ((gpu.specs.slots ?? 2) > limits.maxGpuSlots) {
      notices.push({
        level: 'warn',
        message: `GPU 두께 ${gpu.specs.slots}슬롯 (권장 최대 ${limits.maxGpuSlots}슬롯)`,
      });
    } else {
      notices.push({
        level: 'ok',
        message: `GPU 길이 여유 ${diff}mm (${gpu.specs.lengthMm} / ${limits.maxGpuLengthMm}mm)`,
      });
    }
  }

  psuNotices(selection, notices, caseId);

  const topFan = getCatalogItem(selection.fan_top);
  if (topFan?.specs.fanSizeMm === 140) {
    notices.push({
      level: 'warn',
      message: '상단 140mm 팬은 Mini-ITX 상단 방열판/커넥터와 근접 간섭 가능 (120mm 권장)',
    });
  }

  const rearFan = getCatalogItem(selection.fan_rear);
  if (rearFan?.id === 'dual-nf-a9x25') {
    notices.push({
      level: 'warn',
      message: '후면 상단 92×25mm 팬은 상판 및 상단 팬 레일(S04)과 간섭 가능 (단일 슬림 권장)',
    });
  }

  if (notices.length === 0) {
    notices.push({
      level: 'info',
      message: '부품을 선택하면 위키 스펙 기준 참고 호환성이 표시됩니다.',
    });
  }
  return notices;
}

function evaluateT1(selection: BuildSelection, mode: SpineSlotMode): CompatibilityNotice[] {
  const notices: CompatibilityNotice[] = [];
  const limits = getCaseSpineLimits('formd-t1', mode);
  const L = FORMD_T1_LIMITS;

  notices.push({
    level: 'info',
    message: `스파인 ${limits.label}: GPU 두께 ≤${limits.maxGpuThicknessMm}mm · 쿨러 ≤${limits.maxCoolerHeightMm}mm · 램 ≤${limits.maxRamHeightMm}mm (추정)`,
  });

  const gpu = getCatalogItem(selection.gpu);
  if (gpu) {
    const thickness = gpuThicknessMm(gpu);
    if (gpu.specs.lengthMm && gpu.specs.lengthMm > L.maxGpuLengthMm) {
      notices.push({
        level: 'warn',
        message: `GPU 길이 ${gpu.specs.lengthMm - L.maxGpuLengthMm}mm 초과 (지원 약 ${L.maxGpuLengthMm}mm / 선택 ${gpu.specs.lengthMm}mm)`,
      });
    } else if (gpu.specs.lengthMm) {
      notices.push({
        level: 'ok',
        message: `GPU 길이 여유 ${L.maxGpuLengthMm - gpu.specs.lengthMm}mm (${gpu.specs.lengthMm} / ${L.maxGpuLengthMm}mm)`,
      });
    }
    if (gpu.specs.widthMm && gpu.specs.widthMm > L.maxGpuHeightMm) {
      notices.push({
        level: 'warn',
        message: `GPU 높이(카드 폭) ${gpu.specs.widthMm}mm > 약 ${L.maxGpuHeightMm}mm 내부 여유`,
      });
    }
    if (thickness !== undefined) {
      if (thickness > limits.maxGpuThicknessMm) {
        const fit = spineModesWhere((l) => thickness <= l.maxGpuThicknessMm);
        notices.push({
          level: 'warn',
          message: `GPU 두께 ${thickness}mm > 스파인 ${limits.label} 한도 ${limits.maxGpuThicknessMm}mm`,
        });
        notices.push({ level: 'info', message: spineSuggestion(fit, 'GPU') });
      } else {
        notices.push({
          level: 'ok',
          message: `GPU 두께 여유 ${(limits.maxGpuThicknessMm - thickness).toFixed(1)}mm (${thickness} / ${limits.maxGpuThicknessMm}mm)`,
        });
      }
    }
  }

  const cooler = getCatalogItem(selection.cooler);
  const isAio = Boolean(cooler && (cooler.coolerStyle ?? cooler.specs.coolerStyle) === 'aio');
  if (cooler?.specs.heightMm) {
    const h = cooler.specs.heightMm;
    const prefix = isAio ? 'AIO 펌프 높이' : 'CPU 쿨러 높이';
    if (h > limits.maxCoolerHeightMm) {
      const fit = spineModesWhere((l) => h <= l.maxCoolerHeightMm);
      notices.push({
        level: 'warn',
        message: `${prefix} ${h}mm > 스파인 ${limits.label} 한도 ${limits.maxCoolerHeightMm}mm (P04 측판 간섭)`,
      });
      notices.push({ level: 'info', message: spineSuggestion(fit, isAio ? 'AIO 펌프' : 'CPU 쿨러') });
    } else {
      notices.push({
        level: 'ok',
        message: `${isAio ? 'AIO 펌프' : 'CPU 쿨러'} 여유 ${Number((limits.maxCoolerHeightMm - h).toFixed(2))}mm (${h} / ${limits.maxCoolerHeightMm}mm)`,
      });
    }
    if ((cooler.coolerStyle ?? cooler.specs.coolerStyle) === 'tower' && h > 100) {
      notices.push({ level: 'warn', message: '타워형 쿨러는 T1 측판 사이 공간에 장착 불가 (로우프로파일/AIO만 가능)' });
    }
  } else if (isAio) {
    notices.push({
      level: 'info',
      message: `AIO 펌프 높이 스펙 미상 (3D는 52mm 가정 · 스파인 ${limits.label} 한도 ${limits.maxCoolerHeightMm}mm 확인 필요)`,
    });
  }
  aioRadiatorNotices(selection, notices, 'formd-t1');

  const ram = getCatalogItem(selection.ram);
  if (ram?.specs.heightMm) {
    const h = ram.specs.heightMm;
    if (h > limits.maxRamHeightMm) {
      const fit = spineModesWhere((l) => h <= l.maxRamHeightMm);
      notices.push({
        level: 'warn',
        message: `램 높이 ${h}mm > 스파인 ${limits.label} 한도 ${limits.maxRamHeightMm}mm`,
      });
      notices.push({ level: 'info', message: spineSuggestion(fit, '램') });
    } else {
      notices.push({ level: 'ok', message: `램 높이 여유 ${limits.maxRamHeightMm - h}mm (${h}mm)` });
    }
  }

  // The two spine-dependent constraints pull in opposite directions: report a joint suggestion
  if (gpu && cooler) {
    const gt = gpuThicknessMm(gpu);
    const ch = cooler.specs.heightMm;
    if (gt !== undefined && ch !== undefined) {
      const joint = spineModesWhere(
        (l) => gt <= l.maxGpuThicknessMm && ch <= l.maxCoolerHeightMm
      );
      const hereOk = gt <= limits.maxGpuThicknessMm && ch <= limits.maxCoolerHeightMm;
      if (!hereOk) {
        notices.push({ level: 'info', message: spineSuggestion(joint, 'GPU+쿨러 동시') });
      }
    }
  }

  psuNotices(selection, notices, 'formd-t1');

  const topFan = getCatalogItem(selection.fan_top);
  if (topFan) {
    const size = topFan.specs.fanSizeMm ?? 120;
    const thk = topFan.specs.heightMm ?? 25;
    if (size > L.maxTopFanSizeMm) {
      notices.push({ level: 'warn', message: `하단 듀얼 팬 레일은 120mm 기준 (선택 ${size}mm는 겹침)` });
    }
    if (thk > L.maxTopFanThicknessMm) {
      notices.push({ level: 'warn', message: `하단 팬 두께 ${thk}mm > 레일 여유 ${L.maxTopFanThicknessMm}mm (하판 간섭)` });
    }
  }

  if (selection.fan_rear) {
    notices.push({ level: 'info', message: 'T1은 후면 팬 소켓이 없어 후면 팬 선택은 3D에 표시되지 않습니다.' });
  }

  return notices;
}
