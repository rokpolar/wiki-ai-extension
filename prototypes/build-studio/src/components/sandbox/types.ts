import type { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import type { GlbValidationReport } from '../../engine/domain/glbValidator';
import type { HardwareCatalogItem, PartCategory } from '../../engine/domain/types';

export interface ModelSandboxModalProps {
  open: boolean;
  apiConnected: boolean;
  cases: Array<{ id: string; name: string; wikiTitle?: string; wikiUrl?: string; glbUrl?: string; dimensionsMm?: number[] }>;
  sandboxRotDeg: [number, number, number];
  sandboxOffsetMm: [number, number, number];
  onRefreshCatalog: () => void | Promise<void>;
  caseName: string;
  catalogParts: HardwareCatalogItem[];
  report: GlbValidationReport | null;
  previewActive: boolean;
  getKtx2Loader: () => KTX2Loader | null;
  onReportChange: (next: GlbValidationReport | null) => void;
  onMountPreview: (category: PartCategory) => void;
  onClearPreview: () => void;
  onCopyToast: (msg: string) => void;
  onClose: () => void;
}
