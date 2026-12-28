import { expect, it } from 'vitest';
import rules from '../../backend/data/asset_compat_rules.json';
import {
  ASSET_COMPAT_RULES, getCategoryCompatRule, SANDBOX_CATEGORY_BUDGETS, validateGlbBuffer,
  type SandboxAssetCategory,
} from '../../src/engine/domain/glbValidator';
import { canonicalMountInterface, deriveMountInterface, MOUNT_INTERFACES } from '../../src/engine/assembly/matingSystem';
// @ts-expect-error -- plain .mjs script without type declarations
import * as datumLib from '../../scripts/lib/datum-lib.mjs';
import { makeGlb } from './glb-fixture';

/** `mate_primary` Empty a conforming datum-v2 asset carries at its origin. */
const mate = (mountInterface: string, extras: Record<string, unknown> = {}) => ({
  name: 'mate_primary',
  extras: { role: 'mate', mountInterface, assetSpecVersion: '2.0', ...extras },
});
const socket = (name: string, mountInterface: string, extras: Record<string, unknown> = {}) => ({
  name, extras: { role: 'socket', mountInterface, ...extras },
});
const node = (name: string) => ({ name });

async function check(category: SandboxAssetCategory, options?: Parameters<typeof makeGlb>[0]) {
  const report = await validateGlbBuffer(makeGlb(options), 'test.glb', category);
  report.dispose();
  return report;
}

it('reads the server rules, including budgets and the datum v2 vocabulary', () => {
  expect(ASSET_COMPAT_RULES).toEqual(rules);
  expect(ASSET_COMPAT_RULES.specVersion).toBe('2.0');
  expect(SANDBOX_CATEGORY_BUDGETS.case.maxTris).toBe(rules.categories.case.budgets.maxTris);
  for (const category of Object.keys(rules.categories) as SandboxAssetCategory[]) {
    const rule = getCategoryCompatRule(category);
    expect(rule).not.toHaveProperty('standardMountRotDeg'); // legacy rotation compensation is gone
    expect(rule.requiredNodes).toContain('mate_primary');
    expect(rule.originCheck.type).toBe('datumBounds');
  }
  expect(getCategoryCompatRule('psu').mountInterfaces).toEqual(['psu.sfx.v1', 'psu.atx.v1', 'psu.flex_atx.v1', 'psu.tfx.v1']);
});

it.each(['mobo', 'aio', 'aio_rad', 'case'] as const)('blocks missing %s Empty nodes', async category => {
  const report = await check(category, { nodes: [] });
  expect(report.verdict).toBe('fail');
  expect(report.eligibleForSubmission).toBe(false);
  expect(report.checks.find(c => c.id === 'nodes')).toMatchObject({
    severity: 'fail', detail: expect.stringContaining(getCategoryCompatRule(category).requiredNodes[0]),
  });
  expect(report.checks.find(c => c.id === 'datum')?.severity).toBe('fail');
});

const boardNodes = () => [
  mate('mobo.atx_family.v1'),
  socket('socket_cooler_cpu', 'cooler.cpu.v1'), socket('socket_dimm_1', 'dimm.ddr5.v1'),
  socket('socket_gpu_pcie', 'pcie.x16.v1'),
];

it('accepts a complete datum board and warns when the origin is not the rear-I/O reference', async () => {
  const board = { nodes: boardNodes(), min: [0, 0, 0], max: [0.17, 0.03, 0.17] };
  expect(await check('mobo', board)).toMatchObject({ eligibleForSubmission: true, verdict: 'pass' });
  // A board centred on its footprint (legacy convention) violates the datum origin windows.
  expect((await check('mobo', { nodes: boardNodes(), max: [0.085, 0.03, 0.085] })).verdict).toBe('warn');
});

it('enforces the mate_primary contract: identity origin, known mountInterface, spec version', async () => {
  const box = { min: [0, 0, 0], max: [0.17, 0.03, 0.17] };
  const withMate = (m: Record<string, unknown>) => ({ ...box, nodes: [m, ...boardNodes().slice(1)] });
  const datum = async (m: Record<string, unknown>) => (await check('mobo', withMate(m))).checks.find(c => c.id === 'datum')!;
  expect((await datum(mate('mobo.atx_family.v1'))).severity).toBe('pass');
  expect(await datum(mate('psu.sfx.v1'))).toMatchObject({ severity: 'fail', detail: expect.stringContaining('mountInterface') });
  expect(await datum(mate('mobo.atx_family.v1', { assetSpecVersion: '1.1' }))).toMatchObject({ severity: 'fail' });
  expect(await datum({ ...mate('mobo.atx_family.v1'), translation: [0.01, 0, 0] })).toMatchObject({
    severity: 'fail', detail: expect.stringContaining('원점'),
  });
  const unknown = (await check('mobo', {
    ...box, nodes: [...boardNodes().slice(0, 3), socket('socket_gpu_pcie', 'nope.v9')],
  })).checks.find(c => c.id === 'datum');
  expect(unknown).toMatchObject({ severity: 'warn' });
});

it.each([true, false])('checks fan socket extras (valid=%s)', async valid => {
  const nodes = [
    mate('case.chassis.v1'), socket('socket_mobo_itx', 'mobo.atx_family.v1'),
    socket('socket_gpu_pcie', 'pcie.x16.v1'),
    socket('socket_fan_top_1', 'fan.120.v1', valid ? {} : {
      zone: 'bad', sizes_mm: [121], default_dir: 'exhaust', max_thickness_mm: 25,
    }),
  ];
  const missing = await check('case', { nodes });
  expect(missing.checks.find(c => c.id === 'case-extras')?.severity).toBe('fail');
  const sides = ['left', 'right'].map((label, i) => ({
    mesh: 0, extras: { part: i + 1, label, panelRole: label, travelSpace: 'gltf', travel: [i ? 120 : -120, 0, 0] },
  }));
  const report = await check('case', { nodes: [...nodes, ...sides], panels: true });
  expect(report.checks.find(c => c.id === 'fan-sockets')?.severity).toBe(valid ? 'pass' : 'warn');
  expect(report.verdict).toBe(valid ? 'pass' : 'warn');
  // Partial optional extras (e.g. only sizes_mm for multi-size support) stay valid without boilerplate fields
  const minimalMultiSize = await check('case', {
    nodes: [
      mate('case.chassis.v1'), socket('socket_mobo_itx', 'mobo.atx_family.v1'),
      socket('socket_gpu_pcie', 'pcie.x16.v1'),
      socket('socket_fan_rear_1', 'fan.120.v1', { sizes_mm: [120, 140] }),
      ...sides,
    ],
    panels: true,
  });
  expect(minimalMultiSize.checks.find(c => c.id === 'fan-sockets')?.severity).toBe('pass');
  expect(minimalMultiSize.verdict).toBe('pass');
});

it('requires at least one valid socket_gpu_* on cases and accepts multiple GPU mount sockets', async () => {
  const sides = ['left', 'right'].map((label, i) => ({
    mesh: 0, extras: { part: i + 1, label, panelRole: label, travelSpace: 'gltf', travel: [i ? 120 : -120, 0, 0] },
  }));
  const base = [mate('case.chassis.v1'), socket('socket_mobo_itx', 'mobo.atx_family.v1'), ...sides];
  const noGpu = await check('case', { nodes: base, panels: true });
  expect(noGpu.checks.find(c => c.id === 'gpu-sockets')?.severity).toBe('fail');
  expect(noGpu.eligibleForSubmission).toBe(false);

  const multiGpu = await check('case', {
    nodes: [
      ...base,
      socket('socket_gpu_pcie', 'pcie.x16.v1', { label: '기본 수평', exclusiveGroup: 'gpu_main' }),
      socket('socket_gpu_riser', 'pcie.x16.v1', { label: '후면 라이저', exclusiveGroup: 'gpu_main' }),
    ],
    panels: true,
  });
  expect(multiGpu.checks.find(c => c.id === 'gpu-sockets')?.severity).toBe('pass');
  expect(multiGpu.verdict).toBe('pass');
});

it.each([[0.001, 'warn'], [0.002, 'pass'], [0.3, 'warn']])('checks port spacing and extent at %s m', async (x, severity) => {
  const nodes = [mate('cooler.cpu.v1'), node('port_tube_1'), { name: 'port_tube_2', translation: [x, 0, 0] }];
  expect((await check('aio', { nodes })).verdict).toBe(severity);
});

it.each([[0.001, 'warn'], [0.002, 'pass']])('checks radiator port spacing at %s m', async (x, severity) => {
  const nodes = [mate('rad.360.v1'), node('port_rad_1'), { name: 'port_rad_2', translation: [x, 0, 0] }];
  expect((await check('aio_rad', { nodes })).checks.find(c => c.id === 'nodes')?.severity).toBe(severity);
});

it('accepts every radiator size and rejects a waterblock interface', async () => {
  const datum = async (iface: string) => (await check('aio_rad', {
    nodes: [mate(iface), node('port_rad_1'), { name: 'port_rad_2', translation: [0.04, 0, 0] }],
  })).checks.find(c => c.id === 'datum')?.severity;
  for (const size of [120, 140, 240, 280, 360, 420]) expect(await datum(`rad.${size}.v1`)).toBe('pass');
  expect(await datum('cooler.cpu.v1')).toBe('fail');
});

it('checks datum origin windows (GPU edge, cooler height, PSU centring) and negative scales', async () => {
  const gpu = mate('pcie.x16.v1');
  expect((await check('gpu', { nodes: [gpu], min: [-0.14, -0.04, -0.087], max: [0.0027, 0.0, 0.2] })).verdict).toBe('pass');
  expect((await check('gpu', { nodes: [gpu], max: [0.085, 0.03, 0.05] })).verdict).toBe('warn');
  expect((await check('cooler', { nodes: [mate('cooler.cpu.v1')], max: [0.085, 0.01, 0.085] })).verdict).toBe('warn');
  const psu = mate('psu.atx.v1');
  expect((await check('psu', { nodes: [psu], min: [-0.075, -0.043, 0], max: [0.075, 0.043, 0.14] })).verdict).toBe('pass');
  expect((await check('psu', { nodes: [psu], min: [0.04, 0, 0] })).verdict).toBe('warn');
  expect((await check('ram', { nodes: [mate('dimm.ddr5.v1')], scale: [-1, 1, 1] })).verdict).toBe('fail');
});

it.each<[SandboxAssetCategory, string, boolean]>([
  ['psu', 'psu.tfx.v1', true], ['psu', 'psu.flex_atx.v1', true], ['psu', 'psu.cube.v1', false],
  ['psu', 'pcie.x16.v1', false], ['mobo', 'mobo.atx.v1', true], ['mobo', 'mobo.itx.v1', true],
  ['fan_top', 'fan.92.v1', true], ['fan_top', 'fan.91.v1', true], ['fan_top', 'fan.60.v1', false],
  ['gpu', 'gpu.pcie.v1', true], ['cooler', 'cooler.am5.v1', true], ['cooler', 'gpu.pcie.v1', false],
  ['ram', 'ram.ddr5.v1', true], ['ram', 'constructor', false],
])('accepts a %s mate declared as %s: %s', async (category, mountInterface, accepted) => {
  const datum = async (node: Record<string, unknown>) =>
    (await check(category, { nodes: [node] })).checks.find((c) => c.id === 'datum')!.severity;
  expect(await datum(mate(mountInterface))).toBe(accepted ? 'pass' : 'fail');
  expect(await datum(mate(mountInterface, { assetSpecVersion: '1.1' }))).toBe('fail');
  expect(await datum({ ...mate(mountInterface), translation: [0, 0.01, 0] })).toBe('fail');
});

it('uses the shared names and aliases in the engine and the asset scripts', () => {
  expect(MOUNT_INTERFACES).toEqual(rules.mountInterfaces);
  expect(datumLib.MOUNT_INTERFACES).toEqual(rules.mountInterfaces);
  expect(Object.keys(rules.mountInterfaceAliases)).toHaveLength(5);
  for (const [older, current] of Object.entries(rules.mountInterfaceAliases)) {
    expect(canonicalMountInterface(older)).toBe(current);
    expect(datumLib.canonicalMountInterface(older)).toBe(current);
  }
  expect(canonicalMountInterface('constructor')).toBe('constructor');
  for (const formFactor of ['SFX', 'SFX-L', 'ATX', 'Flex ATX', 'TFX']) {
    expect(rules.categories.psu.mountInterfaces).toContain(deriveMountInterface('psu', formFactor));
  }
});

it('leaves nodes marked excludeFromBodyBounds out of the DB dimension comparison, like the server', async () => {
  const dims = { widthMm: 170, heightMm: 30, depthMm: 170 };
  const compare = async (extras: Record<string, unknown>, options: { panels?: boolean; target?: object } = {}) => {
    // Root node (body mesh) > marked bracket > its own part 200 mm further out.
    const buffer = makeGlb({ panels: options.panels, nodes: [{ extras, children: [2] }, { mesh: 0, translation: [0, 0, 0.2] }] });
    const text = new TextDecoder().decode(new Uint8Array(buffer));
    expect(text).toContain('"children":[2]');
    const report = await validateGlbBuffer(buffer, 'test.glb', 'mobo', options.target ?? dims);
    report.dispose();
    return { check: report.checks.find(c => c.id === 'db-dims')!.severity, dims: report.metrics.dimensionsMm };
  };
  expect(await compare({ excludeFromBodyBounds: true })).toEqual({ check: 'pass', dims: [170, 30, 370] });
  // Only the boolean counts.
  expect((await compare({ excludeFromBodyBounds: 'yes' })).check).toBe('fail');
  expect((await compare({})).check).toBe('fail');
  // Nothing left to compare: the full size is used.
  expect((await compare({ excludeFromBodyBounds: true }, { panels: true })).check).toBe('pass');
});

it.each([
  ['socket_mobo_atx', 'mobo.atx.v1', true], ['socket_mobo_matx', 'mobo.matx.v1', true],
  ['socket_mobo_itx', 'mobo.atx_family.v1', true], ['socket_mobo_atx', undefined, true],
  ['socket_mobo_atx', 'psu.atx.v1', false], ['socket_mobo_', 'mobo.atx.v1', false],
  ['socket_mobo_atx.001', 'mobo.atx.v1', false], ['socket_board', 'mobo.atx.v1', false],
] as const)('lets a case pass with a board socket of any size, like the server: %s %s', async (name, mountInterface, passes) => {
  const panel = (label: string, panelRole: string, part: number, x: number) => ({
    mesh: 0, extras: { part, label, panelRole, travelSpace: 'gltf', travel: [x, 0, 0] },
  });
  const report = await check('case', {
    panels: true, min: [-0.075, 0, -0.165], max: [0.075, 0.262, 0.165],
    nodes: [
      mate('case.chassis.v1'), { name, extras: { role: 'socket', ...(mountInterface && { mountInterface }) } },
      socket('socket_gpu_pcie', 'pcie.x16.v1'), panel('Left', 'left', 1, -120), panel('Right', 'right', 2, 120),
    ],
  });
  const nodes = report.checks.find((c) => c.id === 'nodes')!;
  expect(nodes.severity !== 'fail').toBe(passes);
  expect(report.eligibleForSubmission).toBe(passes);
  if (!passes) expect(nodes.detail).toContain('socket_mobo_*');
});

it.each([
  [24.96, 30, 'warn'], // 5.04 mm off, shown as 5
  [25, 30, 'pass'],
  [90.04, 30, 'fail'], // 60.04 mm off, shown as 60
  [2100, 2100, 'pass'], [2100, 300, 'fail'], // models of any size are compared
] as const)('compares the exact DB dimensions, like the server: %d mm for %d mm', async (size, target, severity) => {
  const report = await validateGlbBuffer(makeGlb({ min: [0, 0, 0], max: [0.1, 0.1, size / 1000] }), 'test.glb', 'gpu', { depthMm: target });
  report.dispose();
  const compared = report.checks.find((c) => c.id === 'db-dims');
  expect(compared?.severity).toBe(severity);
  if (size === 24.96) expect(compared!.detail).toContain('5mm');
});

const finish = (over: Record<string, unknown> = {}) => ({ label: 'Panda', albedoHex: '#F2F3F5', secondaryHex: '#1c2026', ...over });
const caseWith = (extras: Record<string, unknown>) => check('case', { nodes: [mate('case.chassis.v1', extras)] });

it('summarizes embedded case finishes and fixed parts', async () => {
  const report = await caseWith({
    finishes: [finish({ secondaryMetalness: 0.2, secondaryRoughness: 0.8 }), finish({ label: 'Matcha' })],
    fixedParts: [{ role: 'feet', hex: '#181a1f' }],
  });
  expect(report.checks.find((c) => c.id === 'finishes')).toMatchObject({
    severity: 'pass', detail: '2종 (Panda, Matcha) / 고정 파츠 1개',
  });
  expect((await caseWith({})).checks.some((c) => c.id === 'finishes')).toBe(false);
});

it.each([
  [{ finishes: [] }, 'finishes must be a list'],
  [{ finishes: [finish({ albedoHex: 'red' })] }, 'albedoHex'],
  [{ finishes: [finish(), finish()] }, 'duplicate finish id'],
  [{ finishes: [finish({ secondaryRoughness: 1.2 })] }, 'secondaryRoughness'],
  [{ finishes: [finish({ isTwoTone: 'yes' })] }, 'isTwoTone'],
  [{ fixedParts: [{ role: '', hex: '#181a1f' }] }, 'role'],
])('blocks malformed case finishes like the server: %j', async (extras, reason) => {
  const report = await caseWith(extras);
  expect(report.eligibleForSubmission).toBe(false);
  expect(report.checks.find((c) => c.id === 'finishes')).toMatchObject({
    severity: 'fail', detail: expect.stringContaining(reason),
  });
});

it('does not warn about board sockets without an interface or sockets without extras', async () => {
  const report = await check('case', {
    nodes: [mate('case.chassis.v1'), { name: 'socket_mobo_1', extras: { role: 'socket' } }, node('socket_gpu_pcie')],
  });
  expect(report.checks.filter((c) => c.detail.includes('socket_mobo_1') && c.severity === 'warn')).toEqual([]);
});
