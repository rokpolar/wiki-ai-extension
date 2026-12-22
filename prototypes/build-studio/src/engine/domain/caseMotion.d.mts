export function normalizeCaseMotion(extras: Record<string, unknown> | undefined, name?: string): {
  travel: [number, number, number];
  travelSpace: 'blender';
  panelRole?: string;
} | null;
export function validCaseMotion(extras: Record<string, unknown>): boolean;
