import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../src/engine/assembly/socketManager', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  setRaycasterFromPointer: vi.fn(() => false),
}));
vi.mock('../../src/engine/simulation/systemPowerAndRgb', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  objectIsPowerButton: vi.fn(() => false),
}));
vi.mock('../../src/engine/assembly/caseLoader', () => ({
  substituteCaseBatches: vi.fn(),
  restoreCaseBatches: vi.fn(),
}));
vi.mock('../../src/engine/core/AirflowFrameCache', () => ({
  AirflowFrameCache: vi.fn(function (this: Record<string, unknown>) {
    this.invalidate = vi.fn();
    this.dispose = vi.fn();
    this.render = vi.fn();
  }),
}));

import {
  PointerInteractionController,
  type PointerControllerHost,
} from '../../src/engine/core/pointerController';
import {
  RenderLoopController,
  type RenderLoopHost,
  type CameraLerpState,
} from '../../src/engine/core/renderLoopController';
import { restoreCaseBatches, substituteCaseBatches } from '../../src/engine/assembly/caseLoader';
import { AirflowFrameCache } from '../../src/engine/core/AirflowFrameCache';
import type { SocketId } from '../../src/engine/domain/types';
import { createHeadlessStudioEngine } from './studioEngineFixture';

// ---------------------------------------------------------------- Pointer

type Handler = (e: Partial<PointerEvent>) => void;

function makeCanvas() {
  const handlers = new Map<string, Set<Handler>>();
  const el = {
    style: { cursor: '' },
    addEventListener: vi.fn((t: string, h: Handler) => {
      if (!handlers.has(t)) handlers.set(t, new Set());
      handlers.get(t)!.add(h);
    }),
    removeEventListener: vi.fn((t: string, h: Handler) => handlers.get(t)?.delete(h)),
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 100 }),
  };
  const fire = (t: string, e: Partial<PointerEvent> = {}) =>
    handlers.get(t)?.forEach((h) => h({ button: 0, pointerType: 'mouse', isPrimary: true, clientX: 0, clientY: 0, ...e }));
  const count = (t: string) => handlers.get(t)?.size ?? 0;
  return { el, fire, count };
}

function makePointerHost() {
  const canvas = makeCanvas();
  const powerClick = { cancel: vi.fn(), pointerDown: vi.fn(), pointerUp: vi.fn(() => false) };
  let hovered: SocketId | null = null;
  let selected: SocketId | null = null;
  let picked: SocketId | null = null;
  const host = {
    domElement: canvas.el as unknown as HTMLCanvasElement,
    camera: new THREE.PerspectiveCamera(),
    scene: new THREE.Scene(),
    raycaster: new THREE.Raycaster(),
    isCapturing: vi.fn(() => false),
    getCaseRoot: () => new THREE.Group(),
    getCompareRoots: () => [],
    getPowerClick: vi.fn(() => powerClick),
    paintPowerLed: vi.fn(),
    socketsInteractive: vi.fn(() => true),
    pickSocket: vi.fn(() => picked),
    getHoveredSocketId: () => hovered,
    setHoveredSocket: vi.fn((s: SocketId | null) => (hovered = s)),
    clearHoveredSocket: vi.fn(() => (hovered = null)),
    getSelectedSocketId: () => selected,
    selectSocket: vi.fn((s: SocketId | null) => (selected = s)),
    onCompareFocus: vi.fn(),
    invalidate: vi.fn(),
  } satisfies PointerControllerHost;
  return {
    host,
    canvas,
    powerClick,
    setPicked: (s: SocketId | null) => (picked = s),
    setSelected: (s: SocketId | null) => (selected = s),
  };
}

const SOCKET = 'cpu' as SocketId;

describe('PointerInteractionController', () => {
  it('attach() is idempotent', () => {
    const { host, canvas } = makePointerHost();
    const c = new PointerInteractionController(host);
    c.attach();
    c.attach();
    expect(canvas.el.addEventListener).toHaveBeenCalledTimes(5);
    for (const t of ['pointerdown', 'pointermove', 'pointerup', 'pointerleave', 'pointercancel']) expect(canvas.count(t)).toBe(1);
  });

  it('dispose() removes listeners and resets cursor & hover state', () => {
    const { host, canvas } = makePointerHost();
    const c = new PointerInteractionController(host);
    c.attach();
    vi.spyOn(c, 'pointerHitsPower').mockReturnValue(true);
    host.socketsInteractive.mockReturnValue(false);
    canvas.fire('pointermove');
    expect(c.isPowerHovered()).toBe(true);
    expect(canvas.el.style.cursor).toBe('pointer');

    c.dispose();
    expect(canvas.el.removeEventListener).toHaveBeenCalledTimes(5);
    for (const t of ['pointerdown', 'pointermove', 'pointerup', 'pointerleave', 'pointercancel']) expect(canvas.count(t)).toBe(0);
    expect(canvas.el.style.cursor).toBe('');
    expect(c.isPowerHovered()).toBe(false);
    c.detach(); // second detach is safe
    expect(canvas.el.removeEventListener).toHaveBeenCalledTimes(5);
  });

  it('socket hover takes priority over power hover', () => {
    const { host, canvas, setPicked } = makePointerHost();
    const c = new PointerInteractionController(host);
    c.attach();
    const hitsPower = vi.spyOn(c, 'pointerHitsPower').mockReturnValue(true);
    canvas.fire('pointermove');
    expect(c.isPowerHovered()).toBe(true);
    host.paintPowerLed.mockClear();
    host.invalidate.mockClear();
    hitsPower.mockClear();

    setPicked(SOCKET);
    canvas.fire('pointermove');
    expect(c.isPowerHovered()).toBe(false);
    expect(host.paintPowerLed).toHaveBeenCalledWith(false);
    expect(canvas.el.style.cursor).toBe('pointer');
    expect(host.setHoveredSocket).toHaveBeenCalledWith(SOCKET);
    expect(host.invalidate).toHaveBeenCalledTimes(1);
    expect(hitsPower).not.toHaveBeenCalled();

    // Same socket again: no redundant hover callback
    canvas.fire('pointermove');
    expect(host.setHoveredSocket).toHaveBeenCalledTimes(1);
  });

  it('click on socket selects it and cancels power click', () => {
    const { host, canvas, powerClick, setPicked } = makePointerHost();
    new PointerInteractionController(host).attach();
    setPicked(SOCKET);
    canvas.fire('pointerdown', { clientX: 10, clientY: 10 });
    canvas.fire('pointerup', { clientX: 12, clientY: 11 });
    expect(powerClick.cancel).toHaveBeenCalled();
    expect(host.selectSocket).toHaveBeenCalledWith(SOCKET);
    expect(powerClick.pointerUp).not.toHaveBeenCalled();
  });

  it('click on empty canvas deselects the selected socket', () => {
    const { host, canvas, setSelected } = makePointerHost();
    new PointerInteractionController(host).attach();
    setSelected(SOCKET);
    canvas.fire('pointerdown', { clientX: 10, clientY: 10 });
    canvas.fire('pointerup', { clientX: 10, clientY: 10 });
    expect(host.selectSocket).toHaveBeenCalledWith(null);
  });

  it('drag beyond 5px does not trigger click selection', () => {
    const { host, canvas, powerClick, setPicked, setSelected } = makePointerHost();
    new PointerInteractionController(host).attach();
    setPicked(SOCKET);
    canvas.fire('pointerdown', { clientX: 10, clientY: 10 });
    canvas.fire('pointerup', { clientX: 30, clientY: 10 });
    expect(host.selectSocket).not.toHaveBeenCalled();
    expect(powerClick.pointerUp).toHaveBeenCalled();

    setPicked(null);
    setSelected(SOCKET);
    canvas.fire('pointerdown', { clientX: 10, clientY: 10 });
    canvas.fire('pointerup', { clientX: 10, clientY: 40 });
    expect(host.selectSocket).not.toHaveBeenCalled();
  });

  it('multi-finger touch cancels power click', () => {
    const { host, canvas, powerClick } = makePointerHost();
    new PointerInteractionController(host).attach();
    canvas.fire('pointerdown', { pointerType: 'touch', isPrimary: false });
    expect(powerClick.cancel).toHaveBeenCalledTimes(1);
    expect(powerClick.pointerDown).not.toHaveBeenCalled();
  });

  it('secondary touch cancels the primary click entirely', () => {
    const { host, canvas, powerClick, setPicked } = makePointerHost();
    new PointerInteractionController(host).attach();
    setPicked(SOCKET);
    canvas.fire('pointerdown', { pointerType: 'touch', pointerId: 1, clientX: 10, clientY: 10 });
    canvas.fire('pointerdown', { pointerType: 'touch', pointerId: 2, isPrimary: false, clientX: 50, clientY: 50 });
    canvas.fire('pointerup', { pointerType: 'touch', pointerId: 2, isPrimary: false, clientX: 50, clientY: 50 });
    canvas.fire('pointerup', { pointerType: 'touch', pointerId: 1, clientX: 10, clientY: 10 });
    expect(powerClick.cancel).toHaveBeenCalled();
    expect(host.selectSocket).not.toHaveBeenCalled();
  });

  it('pointerup from a different pointerId is ignored', () => {
    const { host, canvas, powerClick, setPicked } = makePointerHost();
    new PointerInteractionController(host).attach();
    setPicked(SOCKET);
    canvas.fire('pointerdown', { pointerId: 1, clientX: 10, clientY: 10 });
    canvas.fire('pointerup', { pointerId: 7, clientX: 10, clientY: 10 });
    expect(host.selectSocket).not.toHaveBeenCalled();
    expect(powerClick.pointerUp).not.toHaveBeenCalled();
    canvas.fire('pointerup', { pointerId: 1, clientX: 10, clientY: 10 });
    expect(host.selectSocket).toHaveBeenCalledWith(SOCKET);
  });

  it('pointercancel drops the in-flight click', () => {
    const { host, canvas, powerClick, setPicked } = makePointerHost();
    new PointerInteractionController(host).attach();
    setPicked(SOCKET);
    canvas.fire('pointerdown', { pointerType: 'touch', pointerId: 1, clientX: 10, clientY: 10 });
    canvas.fire('pointercancel', { pointerType: 'touch', pointerId: 1 });
    expect(powerClick.cancel).toHaveBeenCalledTimes(1);
    canvas.fire('pointerup', { pointerType: 'touch', pointerId: 1, clientX: 10, clientY: 10 });
    expect(host.selectSocket).not.toHaveBeenCalled();
  });

  it('pointercancel from a non-active pointerId keeps the active click', () => {
    const { host, canvas, powerClick, setPicked } = makePointerHost();
    new PointerInteractionController(host).attach();
    setPicked(SOCKET);
    canvas.fire('pointerdown', { pointerType: 'touch', pointerId: 1, clientX: 10, clientY: 10 });
    canvas.fire('pointercancel', { pointerType: 'touch', pointerId: 9 });
    expect(powerClick.cancel).not.toHaveBeenCalled();
    canvas.fire('pointerup', { pointerType: 'touch', pointerId: 1, clientX: 10, clientY: 10 });
    expect(host.selectSocket).toHaveBeenCalledWith(SOCKET);
  });

  it('pointerleave clears activePointerId so the next click works', () => {
    const { host, canvas, setPicked } = makePointerHost();
    new PointerInteractionController(host).attach();
    setPicked(SOCKET);
    canvas.fire('pointerdown', { pointerType: 'touch', pointerId: 1, clientX: 10, clientY: 10 });
    canvas.fire('pointerleave', {});
    canvas.fire('pointerdown', { pointerType: 'touch', pointerId: 2, clientX: 10, clientY: 10 });
    canvas.fire('pointerup', { pointerType: 'touch', pointerId: 2, clientX: 10, clientY: 10 });
    expect(host.selectSocket).toHaveBeenCalledWith(SOCKET);
  });

  it('pointerleave clears hover, resets cursor and cancels power click', () => {
    const { host, canvas, powerClick } = makePointerHost();
    const c = new PointerInteractionController(host);
    c.attach();
    vi.spyOn(c, 'pointerHitsPower').mockReturnValue(true);
    host.socketsInteractive.mockReturnValue(false);
    canvas.fire('pointermove');
    host.invalidate.mockClear();

    canvas.fire('pointerleave');
    expect(powerClick.cancel).toHaveBeenCalled();
    expect(host.clearHoveredSocket).toHaveBeenCalled();
    expect(c.isPowerHovered()).toBe(false);
    expect(canvas.el.style.cursor).toBe('');
    expect(host.paintPowerLed).toHaveBeenLastCalledWith(false);
    expect(host.invalidate).toHaveBeenCalledTimes(1);
  });
});

// ---------------------------------------------------------------- Render loop

let rafQueue: Map<number, FrameRequestCallback>;
let nextRafId: number;
const raf = vi.fn((cb: FrameRequestCallback) => {
  const id = nextRafId++;
  rafQueue.set(id, cb);
  return id;
});
const caf = vi.fn((id: number) => rafQueue.delete(id));

function flushFrame(now: number) {
  const pending = [...rafQueue.entries()];
  rafQueue.clear();
  for (const [, cb] of pending) cb(now);
}

function makeLoopHost(overrides: Partial<RenderLoopHost> = {}) {
  const renderer = { render: vi.fn(), shadowMap: { needsUpdate: false } };
  const host = {
    renderer: renderer as unknown as THREE.WebGLRenderer,
    scene: new THREE.Scene(),
    camera: new THREE.PerspectiveCamera(),
    controls: { update: vi.fn(() => false), target: new THREE.Vector3() } as unknown as RenderLoopHost['controls'],
    isDisposed: vi.fn(() => false),
    isCapturing: vi.fn(() => false),
    isVisibleInViewport: vi.fn(() => true),
    getAirflowMaxFps: () => 30,
    getAirflowParticleSystem: vi.fn(() => null),
    isAirflowParticlesEnabled: vi.fn(() => false),
    getAirflowFanRpm: () => 1000,
    getCurrentExplode: () => 0,
    getDimmContacts: () => [],
    getBatchUnits: vi.fn(() => []),
    animateBuilds: vi.fn(() => false),
    updateActiveRoom: vi.fn(),
    fitShadowCamera: vi.fn(),
    updateSocketBillboards: vi.fn(),
    onFpsSample: vi.fn(),
    ...overrides,
  };
  return { host: host as RenderLoopHost & typeof host, renderer };
}

describe('RenderLoopController', () => {
  beforeEach(() => {
    rafQueue = new Map();
    nextRafId = 1;
    raf.mockClear();
    caf.mockClear();
    vi.mocked(substituteCaseBatches).mockClear();
    vi.mocked(restoreCaseBatches).mockClear();
    vi.stubGlobal('requestAnimationFrame', raf);
    vi.stubGlobal('cancelAnimationFrame', caf);
    vi.spyOn(performance, 'now').mockReturnValue(0);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('invalidate() queues a single RAF', () => {
    const { host } = makeLoopHost();
    const loop = new RenderLoopController(host);
    loop.invalidate();
    loop.invalidate();
    expect(raf).toHaveBeenCalledTimes(1);
    expect(loop.isRunning()).toBe(true);
  });

  it.each([
    ['disposed', { isDisposed: () => true }],
    ['capturing', { isCapturing: () => true }],
    ['offscreen', { isVisibleInViewport: () => false }],
  ])('invalidate() does not queue RAF when %s', (_label, overrides) => {
    const { host } = makeLoopHost(overrides);
    new RenderLoopController(host).invalidate();
    expect(raf).not.toHaveBeenCalled();
  });

  it('camera lerp eases smoothly and finishes at t >= 1', () => {
    const { host } = makeLoopHost();
    const loop = new RenderLoopController(host);
    loop.startCameraLerp({
      startPos: new THREE.Vector3(0, 0, 0),
      endPos: new THREE.Vector3(10, 0, 0),
      startTarget: new THREE.Vector3(),
      endTarget: new THREE.Vector3(0, 5, 0),
      startTime: 0,
      durationMs: 100,
    });
    loop.invalidate();
    const xs: number[] = [];
    for (const now of [25, 50, 75]) {
      flushFrame(now);
      xs.push(host.camera.position.x);
    }
    expect(xs[0]).toBeGreaterThan(0);
    expect(xs[1]).toBeGreaterThan(xs[0]);
    expect(xs[2]).toBeGreaterThan(xs[1]);
    expect(xs[2]).toBeLessThan(10);
    expect(xs[1]).toBeCloseTo(10 * (1 - Math.pow(0.5, 3)));

    flushFrame(120);
    expect(host.camera.position.x).toBe(10);
    expect(host.controls.target.y).toBe(5);
    expect(loop.cancelCameraLerp()).toBeNull();
    flushFrame(140); // one trailing frame after the final lerp step
    expect(rafQueue.size).toBe(0); // loop stops once settled
  });

  it('cancelCameraLerp() returns the active lerp and restoreCameraLerp() restores it', () => {
    const { host } = makeLoopHost();
    const loop = new RenderLoopController(host);
    const lerp: CameraLerpState = {
      startPos: new THREE.Vector3(),
      endPos: new THREE.Vector3(4, 0, 0),
      startTarget: new THREE.Vector3(),
      endTarget: new THREE.Vector3(),
      startTime: 0,
      durationMs: 100,
    };
    loop.startCameraLerp(lerp);
    expect(loop.cancelCameraLerp()).toBe(lerp);
    expect(loop.cancelCameraLerp()).toBeNull();
    loop.restoreCameraLerp(lerp);
    loop.invalidate();
    flushFrame(200);
    expect(host.camera.position.x).toBe(4);
  });

  it('render frame runs builds, room, billboards and shadow fit', () => {
    const { host, renderer } = makeLoopHost();
    renderer.shadowMap.needsUpdate = true;
    const loop = new RenderLoopController(host);
    loop.invalidate();
    flushFrame(16);
    expect(host.animateBuilds).toHaveBeenCalledTimes(1);
    expect(host.updateActiveRoom).toHaveBeenCalled();
    expect(host.fitShadowCamera).toHaveBeenCalled();
    expect(host.updateSocketBillboards).toHaveBeenCalled();
    expect(renderer.render).toHaveBeenCalledWith(host.scene, host.camera);
  });

  it('skips fitShadowCamera when shadow map is clean', () => {
    const { host } = makeLoopHost();
    new RenderLoopController(host).invalidate();
    flushFrame(16);
    expect(host.fitShadowCamera).not.toHaveBeenCalled();
  });

  it('swaps and restores case batches even if render throws', () => {
    const visible = { caseRoot: new THREE.Group(), isolatedUuid: null, isCurrentlyXray: false, caseBatches: [] };
    const xray = { ...visible, caseRoot: new THREE.Group(), isCurrentlyXray: true };
    const { host, renderer } = makeLoopHost({ getBatchUnits: () => [visible, xray] });
    renderer.render.mockImplementation(() => {
      throw new Error('boom');
    });
    new RenderLoopController(host).invalidate();
    expect(() => flushFrame(16)).toThrow('boom');
    expect(substituteCaseBatches).toHaveBeenCalledTimes(1);
    expect(substituteCaseBatches).toHaveBeenCalledWith(visible.caseRoot, visible.caseBatches, expect.any(Array));
    expect(restoreCaseBatches).toHaveBeenCalledTimes(1);
  });

  it('samples FPS after the 800ms window', () => {
    const { host } = makeLoopHost({ animateBuilds: vi.fn(() => true) });
    const loop = new RenderLoopController(host);
    loop.invalidate();
    for (let t = 100; t < 800; t += 100) flushFrame(t);
    expect(host.onFpsSample).not.toHaveBeenCalled();
    flushFrame(800);
    expect(host.onFpsSample).toHaveBeenCalledTimes(1);
    expect(host.onFpsSample).toHaveBeenCalledWith(10); // 8 frames / 0.8s
    expect(loop.fps).toBe(10);
  });

  it('dispose() cancels pending RAF and disposes airflow cache', () => {
    const particles = { update: vi.fn() };
    const { host } = makeLoopHost({
      getAirflowParticleSystem: vi.fn(() => particles as never),
      isAirflowParticlesEnabled: () => true,
    });
    const loop = new RenderLoopController(host);
    loop.invalidate();
    flushFrame(16); // airflow + static view -> creates cache, keeps animating
    expect(AirflowFrameCache).toHaveBeenCalledTimes(1);
    const cache = vi.mocked(AirflowFrameCache).mock.instances[0] as unknown as { dispose: ReturnType<typeof vi.fn> };
    expect(loop.isRunning()).toBe(true);

    loop.dispose();
    expect(caf).toHaveBeenCalledTimes(1);
    expect(loop.isRunning()).toBe(false);
    expect(cache.dispose).toHaveBeenCalledTimes(1);
  });
});

// ---------------------------------------------------------------- Airflow analysis

describe('AirflowAndMotionController analysis', () => {
  const base = { top: 'exhaust', rear: 'exhaust', showArrows: false, showParticles: false, fanRpm: 1200 } as const;

  it('re-entrant onAirflowAnalysis does not duplicate particle systems', () => {
    const { engine, motion } = createHeadlessStudioEngine();
    // Headless (no window/renderer): pixel-ratio resync is irrelevant here.
    (engine as unknown as { syncEffectivePixelRatio: () => void }).syncEffectivePixelRatio = () => {};
    let reentered = false;
    (engine as unknown as { callbacks: Record<string, unknown> }).callbacks.onAirflowAnalysis = () => {
      if (reentered) return;
      reentered = true;
      motion.setAirflowConfig({ ...base, top: 'intake', showParticles: true });
    };
    motion.setAirflowConfig({ ...base, showParticles: true });
    expect(reentered).toBe(true);
    const sys = motion.getAirflowParticleSystem();
    expect(motion.getAirflowRoot().children).toEqual([sys!.group]);
  });

  it('RPM-only change emits updated analysis; unchanged inputs do not re-emit', () => {
    const { engine, motion } = createHeadlessStudioEngine();
    const onAirflowAnalysis = vi.fn();
    (engine as unknown as { callbacks: Record<string, unknown> }).callbacks.onAirflowAnalysis = onAirflowAnalysis;
    motion.setAirflowConfig({ ...base, fanRpm: 1800 });
    expect(onAirflowAnalysis).toHaveBeenCalledTimes(1);
    motion.setAirflowConfig({ ...base, fanRpm: 1800 });
    motion.rebuildAirflow();
    expect(onAirflowAnalysis).toHaveBeenCalledTimes(1);
    motion.setAirflowConfig({ ...base, fanRpm: 2000 });
    expect(onAirflowAnalysis).toHaveBeenCalledTimes(2);
  });
});
