// @vitest-environment node
import { execFileSync } from 'node:child_process';
import { afterEach, describe, expect, it } from 'vitest';
import fixtures from './fixtures/gpu-compatibility.json';
import { getSeedCase } from '../../src/engine/domain/caseRegistry';
import { evaluateCompatibility, setRuntimeCatalog } from '../../src/engine/domain/hardwareCatalog';
import type { BuildSelection, HardwareCatalogItem } from '../../src/engine/domain/types';
// @ts-expect-error -- plain .mjs ops script without type declarations
import * as contracts from '../../scripts/ops/check-api-contracts.mjs';

interface Fixture {
  name: string;
  caseId: string;
  gpu: Record<string, number>;
  coolerMm?: number;
  psuFormFactor?: string;
  topFan?: boolean;
  /** Violated limit -> the limit in effect. */
  over: Partial<Record<'length' | 'height' | 'thickness' | 'slots', number>>;
}
const cases = fixtures as Fixture[];

const part = (id: string, category: string, specs: Record<string, unknown>) => ({
  id, category, name: id, brand: 'Test', subtitle: '', modelTier: 'parametric', socketId: category, specs,
});
function partsOf(fixture: Fixture) {
  return [
    part('test-gpu', 'gpu', fixture.gpu),
    ...(fixture.coolerMm ? [part('test-cooler', 'cooler', { heightMm: fixture.coolerMm })] : []),
    ...(fixture.psuFormFactor ? [part('test-psu', 'psu', { formFactor: fixture.psuFormFactor })] : []),
    ...(fixture.topFan ? [part('test-fan', 'fan_top', { fanSizeMm: 120, heightMm: 15 })] : []),
  ];
}
const selectionOf = (parts: ReturnType<typeof partsOf>) =>
  Object.fromEntries(parts.map(({ id, category }) => [category, id]));

/** The violated GPU limits a list of notices states, in either evaluator's wording. */
function violated(notices: Array<{ level: string; message: string }>): Fixture['over'] {
  const over: Fixture['over'] = {};
  for (const { level, message } of notices) {
    if (level !== 'warn' || !message.startsWith('GPU ')) continue;
    const height = /^GPU 높이 .*?(?:> |지원 )([\d.]+)mm/.exec(message);
    const length = /^GPU 길이 .*지원 ([\d.]+)mm/.exec(message);
    const thickness = /^GPU 두께 .*mm > ([\d.]+)mm/.exec(message);
    const slots = /^GPU 두께 ([\d.]+)슬롯 \((?:권장 )?최대 ([\d.]+)슬롯/.exec(message);
    if (height) over.height = Number(height[1]);
    if (length) over.length = Number(length[1]);
    if (thickness) over.thickness = Number(thickness[1]);
    if (slots && Number(slots[1]) > Number(slots[2])) over.slots = Number(slots[2]);
  }
  return over;
}

function evaluateHere(fixture: Fixture) {
  const parts = partsOf(fixture);
  setRuntimeCatalog(parts as unknown as HardwareCatalogItem[]);
  return evaluateCompatibility(selectionOf(parts) as unknown as BuildSelection, fixture.caseId);
}

afterEach(() => setRuntimeCatalog(null));

describe('GPU limits in the browser', () => {
  it.each(cases)('$name ($caseId)', (fixture) => {
    const notices = evaluateHere(fixture);
    expect(violated(notices)).toEqual(fixture.over);
    const praised = notices.some((n) => n.level === 'ok' && n.message.startsWith('GPU'));
    expect(praised).toBe(!Object.keys(fixture.over).length && fixture.gpu.lengthMm !== undefined);
  });

  it('accepts a case that states only part of its tall-card rule', () => {
    const specs = getSeedCase('fractal-design-terra').specs as Record<string, unknown>;
    const original = { ...specs };
    const fixture = cases.find((f) => f.over.thickness === 59.5)!;
    try {
      delete specs.tallGpuPenaltyMm;
      expect(violated(evaluateHere(fixture))).toEqual({});
      Object.assign(specs, original);
      delete specs.tallGpuThresholdMm;
      expect(violated(evaluateHere(fixture))).toEqual({});
    } finally {
      Object.assign(specs, original);
    }
  });
});

const python: string = contracts.resolvePython();
const backendPythonAvailable = (() => {
  try {
    execFileSync(python, ['-c', 'import fastapi, pydantic'], { stdio: 'ignore' });
    return true;
  } catch {
    return false;
  }
})();

const EVALUATE = `
import json, sys
from app.domain.compatibility import evaluate
from app.domain.models import CaseSpec, CompatibilityRequest, HardwarePartSpec
cases = {c["id"]: CaseSpec.model_validate(c) for c in json.load(open("data/sffwiki_seed.json", encoding="utf-8"))["cases"]}
out = []
for job in json.load(sys.stdin):
    parts = {p["id"]: HardwarePartSpec.model_validate(p) for p in job["parts"]}
    request = CompatibilityRequest(caseId=job["caseId"], selection=job["selection"])
    out.append([n.model_dump() for n in evaluate(request, cases[job["caseId"]], parts).notices])
json.dump(out, sys.stdout)
`;

describe.skipIf(!backendPythonAvailable)('GPU limits on the server', () => {
  it('finds the same violations and limits as the browser', () => {
    const jobs = cases.map((fixture) => {
      const parts = partsOf(fixture);
      return { caseId: fixture.caseId, parts, selection: selectionOf(parts) };
    });
    const answers = JSON.parse(execFileSync(python, ['-c', EVALUATE], {
      cwd: contracts.BACKEND_DIR, input: JSON.stringify(jobs), encoding: 'utf8',
    })) as Array<Array<{ level: string; message: string }>>;
    expect(answers).toHaveLength(cases.length);
    cases.forEach((fixture, i) => expect(violated(answers[i]), fixture.name).toEqual(fixture.over));
  }, 60_000);
});
