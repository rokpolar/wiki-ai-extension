import * as THREE from 'three';
import { StudioEngine } from '../../src/engine/StudioEngine';
import type { ComparisonCoordinator } from '../../src/engine/core/comparisonCoordinator';
import type { EnvironmentController } from '../../src/engine/rendering/environmentController';
import type { AirflowAndMotionController } from '../../src/engine/simulation/airflowAndMotionController';
import { FanAnimator } from '../../src/engine/simulation/fanAnimator';
import { RgbController } from '../../src/engine/simulation/rgbController';
import { DEFAULT_BUILD_SELECTION, DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import type { BuildSelection, StudioConfig } from '../../src/engine/domain/types';

/**
 * Engine state a headless test may seed (everything else keeps a safe default).
 * Method entries replace the engine's own implementation on the instance (spies / stubs).
 */
export interface HeadlessStudioEngineOverrides {
  config?: Partial<StudioConfig>;
  selection?: BuildSelection;
  [field: string]: unknown;
}

export interface HeadlessStudioEngineOptions {
  /** DI for the motion controller's animators (to inspect fan handles etc.). */
  fanAnimator?: FanAnimator;
  rgbController?: RgbController;
}

/** Private surface the fixture is allowed to touch; keeps the cast in one audited place. */
interface EngineInternals {
  config: StudioConfig;
  selection: BuildSelection;
  comparison?: ComparisonCoordinator;
  envController?: EnvironmentController;
  motionController?: AirflowAndMotionController;
  initSubsystems(motionDeps?: { fanAnimator?: FanAnimator; rgbController?: RgbController }): void;
}

export interface HeadlessStudioEngine {
  engine: StudioEngine;
  comparison: ComparisonCoordinator;
  motion: AirflowAndMotionController;
}

/**
 * Builds a StudioEngine without a WebGL renderer: real prototype methods, real
 * subsystem controllers (motion/airflow, comparison, environment), seeded with sane
 * defaults so tests only list the state they care about.
 */
export function createHeadlessStudioEngine(
  overrides: HeadlessStudioEngineOverrides = {},
  options: HeadlessStudioEngineOptions = {},
): HeadlessStudioEngine {
  const { config, selection, ...fields } = overrides;
  const fullConfig: StudioConfig = { ...DEFAULT_STUDIO_CONFIG, ...config };
  const engine = Object.create(StudioEngine.prototype) as StudioEngine;
  const caseRoot = new THREE.Group();
  const socketRoot = new THREE.Group();
  const cableRoot = new THREE.Group();
  const aioTubeRoot = new THREE.Group();
  caseRoot.add(socketRoot, cableRoot, aioTubeRoot);
  const state: Record<string, unknown> = {
    config: fullConfig,
    selection: { ...(selection ?? DEFAULT_BUILD_SELECTION) },
    callbacks: {},
    caseDef: getCaseDefinition(fullConfig.caseId),
    caseRoot,
    socketRoot,
    cableRoot,
    aioTubeRoot,
    roomRoot: new THREE.Group(),
    contactShadowMesh: new THREE.Mesh(),
    shellBounds: new THREE.Box3(),
    caseNodes: [],
    caseSocketFrames: new Map(),
    boardSocketFrames: new Map(),
    sockets: new Map(),
    mountedHardware: new Map(),
    mountMeta: new Map(),
    glbHardwarePool: new Map(),
    glbLoadingPromises: new Map(),
    glbFailedIds: new Set(),
    sharedEngineTextures: new Set(),
    mountWarnings: [],
    dimmContacts: [],
    disposables: [],
    selectionVersion: 0,
    currentExplode: 0,
    currentSideOpen: 0,
    currentSpineDeltaX: 0,
    targetSpineDeltaX: 0,
    feetBottomY: -0.006,
    metrics: { caseTriangles: 0, caseMeshes: 0, hardwareTriangles: 0, totalTriangles: 0, loadTimeMs: 0, glbBytes: 0, fps: 0 },
    camera: new THREE.PerspectiveCamera(),
    ...fields,
  };
  Object.assign(engine, state);

  const internals = engine as unknown as EngineInternals;
  internals.initSubsystems({ fanAnimator: options.fanAnimator, rgbController: options.rgbController });

  return { engine, comparison: internals.comparison!, motion: internals.motionController! };
}
