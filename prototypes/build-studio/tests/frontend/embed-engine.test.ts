// @vitest-environment jsdom
import * as THREE from 'three';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { EmbedEngine } from '../../src/engine/EmbedEngine';

const mocks = vi.hoisted(() => ({
  render: vi.fn(), createRenderer: vi.fn(), renderEnvironment: vi.fn(),
  disposeEnvironment: vi.fn(), loadModel: vi.fn(), shadowSizes: [] as number[],
  controls: undefined as unknown as {
    moveFrames: number;
    dispatchEvent: (event: { type: string }) => void;
  },
}));

vi.mock('three', async (importOriginal) => {
  const actual = await importOriginal<typeof THREE>();
  return {
    ...actual,
    WebGLRenderer: class {
      domElement = document.createElement('canvas');
      shadowMap = {};
      capabilities = { getMaxAnisotropy: () => 8 };
      private ratio = 1;
      constructor() { mocks.createRenderer(); }
      setPixelRatio(ratio: number) { this.ratio = ratio; }
      getPixelRatio() { return this.ratio; }
      setSize() {}
      render(scene: THREE.Scene, camera: THREE.Camera) {
        const key = scene.children.find((obj) => obj instanceof actual.DirectionalLight) as THREE.DirectionalLight;
        mocks.shadowSizes.push(key.shadow.mapSize.x);
        mocks.render(scene.background, camera, this.ratio);
      }
      dispose() {}
      forceContextLoss() {}
    },
    PMREMGenerator: class {
      compileEquirectangularShader() {}
      dispose() {}
    },
  };
});

vi.mock('three/examples/jsm/controls/OrbitControls.js', async () => {
  const { EventDispatcher, Vector3 } = await import('three');
  return {
    OrbitControls: class extends EventDispatcher<{ start: {}; change: {}; end: {} }> {
      target = new Vector3();
      moveFrames = 0;
      constructor(private camera: THREE.PerspectiveCamera) {
        super();
        mocks.controls = this;
      }
      update() {
        if (this.moveFrames <= 0) return false;
        this.moveFrames--;
        this.camera.position.x += 0.01;
        this.dispatchEvent({ type: 'change' });
        return true;
      }
      dispose() {}
    },
  };
});

vi.mock('../../src/engine/rendering/studioEnvironment', async () => {
  const { Texture } = await import('three');
  return {
    buildStudioEnvMap: () => {
      mocks.renderEnvironment();
      return { texture: new Texture(), dispose: mocks.disposeEnvironment };
    },
    createContactShadowTexture: () => new Texture(),
  };
});

vi.mock('../../src/engine/rendering/pbrTextures', async () => {
  const { Texture } = await import('three');
  return {
    createAnodizedAluminumGrain: () => ({ roughnessMap: new Texture(), bumpMap: new Texture() }),
  };
});

vi.mock('three/examples/jsm/loaders/KTX2Loader.js', () => ({
  KTX2Loader: class {
    setTranscoderPath() {}
    detectSupport() {}
    dispose() {}
  },
}));

vi.mock('three/examples/jsm/loaders/GLTFLoader.js', async () => {
  const three = await import('three');
  return {
    GLTFLoader: class {
      setMeshoptDecoder() {}
      setKTX2Loader() {}
      load(url: string, loaded: (result: { scene: THREE.Group }) => void) {
        mocks.loadModel(url);
        const mesh = new three.Mesh(new three.BoxGeometry(1, 1, 1), new three.MeshStandardMaterial());
        loaded({ scene: new three.Group().add(mesh) });
      }
    },
  };
});

const frames = new Map<number, FrameRequestCallback>();
let now = 0;
let nextId = 0;
const engines: EmbedEngine[] = [];
let resized: () => void;

function advance() {
  const pending = [...frames.values()];
  frames.clear();
  now += 1000 / 60;
  for (const fn of pending) fn(now);
}

function createEngine(autoRotate: boolean) {
  const host = document.createElement('div');
  document.body.append(host);
  const engine = new EmbedEngine(host, { autoRotate });
  engines.push(engine);
  return { engine, host };
}

beforeEach(() => {
  vi.clearAllMocks();
  frames.clear();
  mocks.shadowSizes.length = 0;
  now = 0;
  vi.stubGlobal('innerWidth', 1280);
  vi.stubGlobal('devicePixelRatio', 3);
  vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false })));
  vi.stubGlobal('requestAnimationFrame', (fn: FrameRequestCallback) => {
    frames.set(++nextId, fn);
    return nextId;
  });
  vi.stubGlobal('cancelAnimationFrame', (id: number) => frames.delete(id));
  vi.stubGlobal('ResizeObserver', class {
    constructor(fn: () => void) { resized = fn; }
    observe() {}
    disconnect() {}
  });
});

afterEach(() => {
  for (const engine of engines.splice(0)) engine.dispose();
  vi.unstubAllGlobals();
  document.body.replaceChildren();
});

it('sleeps at rest and renders control input, damping, rotation, and pause/resume', () => {
  const { engine } = createEngine(false);
  advance();
  expect(mocks.render).toHaveBeenCalledOnce();
  expect(frames.size).toBe(0);

  mocks.controls.dispatchEvent({ type: 'start' });
  mocks.controls.moveFrames = 2;
  mocks.controls.dispatchEvent({ type: 'change' });
  mocks.controls.dispatchEvent({ type: 'end' });
  expect(frames.size).toBe(1);
  advance();
  expect(frames.size).toBe(1);
  advance();
  advance();
  expect(frames.size).toBe(0);
  expect(mocks.render).toHaveBeenCalledTimes(4);

  engine.setAutoRotate(true);
  advance();
  expect(frames.size).toBe(1);
  mocks.controls.dispatchEvent({ type: 'start' });
  advance();
  expect(frames.size).toBe(0);

  engine.setAutoRotate(true);
  engine.setPaused(true);
  expect(frames.size).toBe(0);
  engine.setPaused(false);
  advance();
  expect(frames.size).toBe(1);
  engine.setAutoRotate(false);
  advance();
  expect(frames.size).toBe(0);
  engine.resetCamera();
  advance();
  expect(frames.size).toBe(0);
});

it('changes theme in place on a loaded AIO and requests one frame without reloading assets', async () => {
  const { engine, host } = createEngine(false);
  await engine.loadAsset({
    id: 'aio-test', kind: 'part', glbUrl: '/models/block.glb', radiatorGlbUrl: '/models/radiator.glb',
  });
  advance();
  const canvas = host.querySelector('canvas');
  expect(mocks.loadModel).toHaveBeenCalledTimes(2);
  const before = mocks.render.mock.calls.length;
  engine.setTheme('light');
  engine.setTheme('light');
  expect(frames.size).toBe(1);
  advance();
  expect(mocks.render).toHaveBeenCalledTimes(before + 1);
  expect(mocks.render.mock.lastCall![0].getHexString()).toBe('eef1f6');
  expect(frames.size).toBe(0);
  expect(mocks.createRenderer).toHaveBeenCalledOnce();
  expect(mocks.renderEnvironment).toHaveBeenCalledTimes(2);
  expect(mocks.disposeEnvironment).toHaveBeenCalledOnce();
  expect(mocks.loadModel).toHaveBeenCalledTimes(2);
  expect(host.querySelector('canvas')).toBe(canvas);
});

it('caps desktop DPR at 2 and mobile or Save-Data at 1.25 with a 512 shadow map', () => {
  createEngine(false);
  advance();
  expect(mocks.render.mock.lastCall![2]).toBe(2);
  expect(mocks.shadowSizes.at(-1)).toBe(1024);
  vi.stubGlobal('innerWidth', 700);
  resized();
  advance();
  expect(mocks.render.mock.lastCall![2]).toBe(1.25);
  expect(mocks.shadowSizes.at(-1)).toBe(512);
  vi.stubGlobal('innerWidth', 1280);
  vi.stubGlobal('navigator', { connection: { saveData: true } });
  createEngine(false);
  advance();
  expect(mocks.render.mock.lastCall![2]).toBe(1.25);
  expect(mocks.shadowSizes.at(-1)).toBe(512);
});
