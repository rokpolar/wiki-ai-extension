import { getSeedCase } from '../domain/caseRegistry';
import * as THREE from 'three';
import { analyzeAirflow, type AirflowAnalysis } from './airflowAnalyzer';
import { getCatalogItem } from '../domain/hardwareCatalog';
import type { AirflowConfig, BuildSelection, CaseId, QualityTier } from '../domain/types';

interface StreamlineDef {
  curve: THREE.CatmullRomCurve3;
  /** Thermal color factor at curve start (0 = cool intake blue, 0.5 = warm amber, 1 = hot exhaust red-orange) */
  tempStart: number;
  /** Thermal color factor at curve end */
  tempEnd: number;
  /** Relative speed multiplier */
  speedScale: number;
  /** Radius scale for streamline ribbon */
  radiusScale: number;
}

const STREAMLINE_VERT = /* glsl */ `
  attribute float aU;
  attribute float aTemp;
  attribute float aSeed;
  attribute float aSpeed;

  varying float vU;
  varying float vTemp;
  varying float vSeed;
  varying float vSpeed;

  void main() {
    vU = aU;
    vTemp = aTemp;
    vSeed = aSeed;
    vSpeed = aSpeed;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const STREAMLINE_FRAG = /* glsl */ `
  uniform highp sampler2D uSceneDepth;
  uniform bool uCached;
  uniform float uTime;
  uniform float uRpmNorm;

  varying float vU;
  varying float vTemp;
  varying float vSeed;
  varying float vSpeed;

  vec3 sampleThermal(float t) {
    vec3 cool = vec3(0.220, 0.741, 0.973);   // #38bdf8
    vec3 mid  = vec3(0.984, 0.749, 0.141);   // #fbbf24
    vec3 hot  = vec3(0.976, 0.451, 0.086);   // #f97316
    vec3 peak = vec3(0.937, 0.267, 0.267);   // #ef4444
    float c = clamp(t, 0.0, 1.0);
    if (c < 0.45) return mix(cool, mid, c / 0.45);
    if (c < 0.80) return mix(mid, hot, (c - 0.45) / 0.35);
    return mix(hot, peak, (c - 0.80) / 0.20);
  }

  void main() {
    // Test only the narrow streamline fragments instead of rewriting fullscreen depth.
    if (uCached && gl_FragCoord.z > texelFetch(uSceneDepth, ivec2(gl_FragCoord.xy), 0).r) discard;
    // Smooth entry/exit fade along the streamline
    float edgeFade = smoothstep(0.0, 0.10, vU) * (1.0 - smoothstep(0.86, 1.0, vU));
    if (edgeFade <= 0.002) discard;

    // Animated directional comet pulses along +vU (head sharp, tail smoothly tapered)
    float pulseFreq = 3.2;
    float phase = fract(vU * pulseFreq - uTime * 1.45 * vSpeed + vSeed);

    // Higher RPM slightly elongates the luminous tail for speed perception
    float tailLen = clamp(0.30 + uRpmNorm * 0.12, 0.28, 0.56);
    float headPos = 0.86;
    float pulse = 0.0;
    if (phase <= headPos) {
      float d = (headPos - phase) / tailLen;
      pulse = pow(clamp(1.0 - d, 0.0, 1.0), 1.85);
    } else {
      // Crisp leading edge
      float d = (phase - headPos) / (1.0 - headPos);
      pulse = 1.0 - smoothstep(0.0, 1.0, d);
    }

    vec3 baseColor = sampleThermal(vTemp);
    // Subtle hot-core highlight at pulse crest so streaks read clearly on both dark & white studios
    vec3 col = mix(baseColor, vec3(1.0), pulse * 0.28);

    float guideAlpha = 0.14;
    float pulseAlpha = pulse * (0.76 + 0.12 * clamp(uRpmNorm * 0.5, 0.0, 1.0));
    float alpha = clamp(guideAlpha + pulseAlpha, 0.0, 0.96) * edgeFade;

    gl_FragColor = vec4(col, alpha);
  }
`;

function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * GPU-driven Stage 2 Airflow Streamline System.
 * Merges all case streamlines into a SINGLE BufferGeometry (1 draw call) and animates
 * thermal-gradient directional pulses entirely in the fragment shader.
 * Per-frame CPU cost: updating two scalar uniforms (0 loops, 0 allocations, 0 buffer uploads).
 */
export class AirflowParticleSystem {
  public readonly group: THREE.Group;
  private readonly streamlines: StreamlineDef[] = [];
  private shaderMat: THREE.ShaderMaterial | null = null;
  private elapsedSec = 0;

  constructor(
    airflow: AirflowConfig,
    selection: BuildSelection,
    socketPositions: ReadonlyMap<string, THREE.Vector3>,
    caseId: CaseId,
    options?: {
      spineDeltaX?: number;
      qualityTier?: QualityTier;
      initialElapsedSec?: number;
    }
  ) {
    this.group = new THREE.Group();
    this.group.name = 'airflow_particles';
    this.group.layers.set(1);
    this.elapsedSec = options?.initialElapsedSec ?? 0;

    if (!airflow.showParticles) return;

    const spineDeltaX = options?.spineDeltaX ?? 0;
    const analysis = analyzeAirflow(selection, airflow, caseId);

    const chassis = getSeedCase(caseId);
    if (chassis.supportedMotherboards.includes('ATX')) {
      const depth = chassis.dimensionsMm[1] / 2000;
      const gpu = socketPositions.get('socket_gpu_pcie');
      const cpu = socketPositions.get('socket_cooler_cpu');
      for (const x of [-0.045, -0.015, 0.015]) {
        if (gpu && selection.gpu) {
          this.addCurve([[x, gpu.y - .065, depth], [x, gpu.y - .06, .1],
            [x, gpu.y, .08], [x, gpu.y + .07, .055]], 0, .78);
        }
        if (analysis.hasPsuLoop) {
          this.addCurve([[x, 0, .08 - depth], [x, .055, .08 - depth], [x, .063, -depth]], 0, .55);
        }
        for (const zone of ['top', 'rear'] as const) {
          if (zone === 'rear' ? !selection.fan_rear : !selection.fan_top && analysis.coolerRole !== 'aio') continue;
          for (const [key, fan] of socketPositions) {
            if (!key.startsWith('socket_fan_' + zone + '_')) continue;
            const top = zone === 'top';
            const fx = fan.x + x;
            const path: [number, number, number][] = [
              [fx, cpu?.y ?? fan.y - .09, depth],
              [fx, cpu?.y ?? fan.y - .09, top ? fan.z : 0],
              [fx, fan.y, fan.z],
              [fx, fan.y + (top ? .04 : 0), fan.z - (top ? 0 : .04)],
            ];
            this.addCurve(airflow[zone] === 'intake' ? path.reverse() : path, 0, .85);
          }
        }
      }
    } else if (chassis.layout === 'sandwich') {
      this.buildSandwichStreamlines(
        caseId !== 'formd-t1',
        airflow,
        selection,
        socketPositions,
        spineDeltaX,
        analysis
      );
    } else {
      this.buildLpP8Streamlines(airflow, selection, socketPositions, analysis);
    }

    if (this.streamlines.length === 0) return;

    this.buildMergedStreamlineMesh(options?.qualityTier ?? 'high', airflow.fanRpm);
  }

  public setSceneDepth(depth: THREE.DepthTexture | null): void {
    if (!this.shaderMat) return;
    this.shaderMat.uniforms.uSceneDepth.value = depth;
    this.shaderMat.uniforms.uCached.value = depth !== null;
    this.shaderMat.depthTest = depth === null;
  }

  public getElapsedSec(): number {
    return this.elapsedSec;
  }

  private addCurve(
    points: [number, number, number][],
    tempStart: number,
    tempEnd: number,
    speedScale = 1.0,
    radiusScale = 1.0
  ): void {
    const vecs = points.map(([x, y, z]) => new THREE.Vector3(x, y, z));
    const curve = new THREE.CatmullRomCurve3(vecs, false, 'catmullrom', 0.45);
    this.streamlines.push({
      curve,
      tempStart,
      tempEnd,
      speedScale,
      radiusScale,
    });
  }

  private buildLpP8Streamlines(
    airflow: AirflowConfig,
    selection: BuildSelection,
    socketPositions: ReadonlyMap<string, THREE.Vector3>,
    analysis: AirflowAnalysis
  ): void {
    const topPos = socketPositions.get('socket_fan_top_1');
    const rear1Pos = socketPositions.get('socket_fan_rear_1');
    const rear2Pos = socketPositions.get('socket_fan_rear_2');
    const coolerPos = socketPositions.get('socket_cooler_cpu');
    // `socket_psu_sfx` sits on the AC-inlet face of the datum (see Mechanical Datum Contract v2); the loop starts
    // from the SFX body centre, which is half the 63.5mm thickness below and 50mm inside that face.
    const psuFace = socketPositions.get('socket_psu_sfx');
    const psuPos = psuFace && new THREE.Vector3(psuFace.x + 0.03175, psuFace.y - 0.0505, psuFace.z);

    const topExhaust = airflow.top === 'exhaust';
    const rearExhaust = airflow.rear === 'exhaust';

    // 1. GPU cooler role: flow-through (RTX 5090 FE vertical thermal plume) vs open-air diffusion
    if (analysis.gpuRole === 'flow-through') {
      for (const [zOff, xOff] of [
        [-0.085, -0.028],
        [-0.015, -0.012],
        [0.055, -0.022],
        [-0.045, 0.018],
      ] as [number, number][]) {
        this.addCurve(
          [
            [xOff, -0.035, zOff],
            [xOff, 0.022, zOff * 0.94],
            [xOff * 0.88, 0.095, zOff * 0.85],
            [xOff * 0.72, 0.168, zOff * 0.72],
          ],
          0.0,
          0.76,
          0.95,
          1.02
        );
      }
    } else if (analysis.gpuRole === 'open-air') {
      for (const [zOff, xOff] of [
        [-0.07, -0.024],
        [0.01, -0.014],
        [0.07, -0.024],
      ] as [number, number][]) {
        this.addCurve(
          [
            [xOff, -0.035, zOff],
            [xOff, 0.02, zOff],
            [xOff - 0.022, 0.068, zOff * 0.9],
            [xOff - 0.012, 0.125, zOff * 0.78],
          ],
          0.0,
          0.56,
          0.82,
          0.9
        );
      }
    }

    // 2. CPU cooler role: tower (horizontal front->rear) vs top-down (radial spread over board)
    if (coolerPos && analysis.coolerRole === 'tower') {
      for (const yOff of [-0.022, 0.018]) {
        const cy = coolerPos.y + yOff;
        if (analysis.hasTowerRearCollision) {
          // Collision with rear intake: horizontal stream deflects sharply upward into turbulence
          this.addCurve(
            [
              [coolerPos.x - 0.045, cy, coolerPos.z + 0.065],
              [coolerPos.x - 0.052, cy, coolerPos.z + 0.01],
              [coolerPos.x - 0.055, cy + 0.01, coolerPos.z - 0.038],
              [coolerPos.x - 0.04, cy + 0.058, coolerPos.z - 0.045],
            ],
            0.32,
            0.94,
            1.02,
            0.95
          );
        } else {
          this.addCurve(
            [
              [coolerPos.x - 0.048, cy, coolerPos.z + 0.068],
              [coolerPos.x - 0.052, cy, coolerPos.z + 0.012],
              [coolerPos.x - 0.052, cy, coolerPos.z - 0.042],
              [coolerPos.x - 0.045, cy + 0.008, coolerPos.z - 0.088],
            ],
            0.22,
            0.85,
            1.0,
            0.92
          );
        }
      }
    } else if (coolerPos && analysis.coolerRole === 'top-down') {
      // Top-down radial spread: blows toward motherboard (+X) then fans out across VRM/RAM/upward
      const radialDirs: [number, number][] = [
        [0, 0.052], // upward toward top exhaust
        [0, -0.042], // downward
        [-0.048, 0.012], // toward rear exhaust
        [0.048, 0.012], // toward RAM/front
      ];
      for (const [dz, dy] of radialDirs) {
        this.addCurve(
          [
            [coolerPos.x - 0.072, coolerPos.y, coolerPos.z],
            [coolerPos.x - 0.032, coolerPos.y, coolerPos.z],
            [coolerPos.x - 0.008, coolerPos.y + dy * 0.55, coolerPos.z + dz * 0.55],
            [coolerPos.x - 0.016, coolerPos.y + dy, coolerPos.z + dz],
          ],
          0.12,
          0.74,
          0.92,
          0.86
        );
      }
    }

    // 3. PSU independent cooling loop (front-window intake -> upward exhaust)
    if (analysis.hasPsuLoop && psuPos) {
      for (const zOff of [-0.018, 0.018]) {
        this.addCurve(
          [
            [psuPos.x - 0.075, psuPos.y - 0.035, psuPos.z + zOff],
            [psuPos.x - 0.025, psuPos.y - 0.03, psuPos.z + zOff],
            [psuPos.x - 0.005, psuPos.y + 0.002, psuPos.z + zOff],
            [psuPos.x, psuPos.y + 0.048, psuPos.z + zOff],
          ],
          0.0,
          0.55,
          0.75,
          0.78
        );
      }
    }

    // 4. Top system fan / AIO radiator streamlines
    const hasTopCooling = Boolean(selection.fan_top) || analysis.coolerRole === 'aio';
    const isAio = analysis.coolerRole === 'aio';
    if (hasTopCooling && topPos) {
      const lanes: [number, number][] = [
        [-0.036, -0.028],
        [0.036, -0.028],
        [-0.036, 0.028],
        [0.036, 0.028],
        [0.0, 0.0],
      ];
      for (const [xOff, zOff] of lanes) {
        const tx = topPos.x + xOff;
        const tz = topPos.z + zOff;
        if (topExhaust) {
          this.addCurve(
            [
              [tx * 0.85, 0.115, tz + 0.025],
              [tx * 0.95, 0.178, tz + 0.01],
              [tx, topPos.y - 0.008, tz],
              [tx, topPos.y + 0.048, tz],
              [tx * 1.06, topPos.y + 0.105, tz],
            ],
            isAio ? 0.55 : 0.38,
            1.0,
            isAio ? 0.96 : 1.05,
            isAio ? 1.15 : 1.05
          );
        } else if (analysis.hasShortCircuit && rear1Pos && zOff <= 0) {
          // Short-circuit path: cool top intake curves straight out through rear exhaust
          this.addCurve(
            [
              [tx, topPos.y + 0.095, tz],
              [tx, topPos.y + 0.032, tz],
              [tx * 0.85, topPos.y - 0.03, tz - 0.025],
              [rear1Pos.x + xOff * 0.4, rear1Pos.y + 0.02, rear1Pos.z - 0.02],
              [rear1Pos.x + xOff * 0.4, rear1Pos.y + 0.01, rear1Pos.z - 0.085],
            ],
            isAio ? 0.28 : 0.0,
            isAio ? 0.82 : 0.48,
            1.08,
            0.98
          );
        } else {
          this.addCurve(
            [
              [tx * 1.05, topPos.y + 0.105, tz],
              [tx, topPos.y + 0.042, tz],
              [tx, topPos.y - 0.015, tz],
              [tx * 0.9, 0.175, tz - 0.01],
              [tx * 0.8, 0.115, tz - 0.03],
            ],
            isAio ? 0.22 : 0.0,
            isAio ? 0.78 : 0.42,
            1.0,
            1.05
          );
        }
      }
    }

    // 5. Rear system fan streamlines
    if (selection.fan_rear) {
      const rearPositions: THREE.Vector3[] = [];
      if (rear1Pos) rearPositions.push(rear1Pos);
      if ((getCatalogItem(selection.fan_rear)?.fanCount ?? 1) >= 2 && rear2Pos) rearPositions.push(rear2Pos);

      for (const rPos of rearPositions) {
        for (const [xOff, yOff] of [
          [-0.018, -0.014],
          [0.018, 0.014],
          [0.0, 0.0],
        ] as [number, number][]) {
          const rx = rPos.x + xOff;
          const ry = rPos.y + yOff;
          if (rearExhaust) {
            this.addCurve(
              [
                [rx + 0.02, ry - 0.012, rPos.z + 0.115],
                [rx + 0.008, ry - 0.004, rPos.z + 0.055],
                [rx, ry, rPos.z + 0.005],
                [rx, ry, rPos.z - 0.045],
                [rx, ry + 0.006, rPos.z - 0.095],
              ],
              0.45,
              1.0,
              1.05,
              0.95
            );
          } else {
            this.addCurve(
              [
                [rx, ry, rPos.z - 0.095],
                [rx, ry, rPos.z - 0.038],
                [rx, ry, rPos.z + 0.012],
                [
                  rx + 0.01,
                  ry + (analysis.hasTowerRearCollision ? 0.036 : 0.012),
                  rPos.z + 0.058,
                ],
                [
                  rx + 0.016,
                  ry + (analysis.hasTowerRearCollision ? 0.072 : 0.038),
                  rPos.z + (analysis.hasTowerRearCollision ? 0.085 : 0.12),
                ],
              ],
              0.0,
              analysis.hasTowerRearCollision ? 0.72 : 0.52,
              0.95,
              0.95
            );
          }
        }
      }
    }
  }

  private buildSandwichStreamlines(
    topMounted: boolean,
    airflow: AirflowConfig,
    selection: BuildSelection,
    socketPositions: ReadonlyMap<string, THREE.Vector3>,
    spineDeltaX: number,
    analysis: AirflowAnalysis
  ): void {
    const fanPos = socketPositions.get('socket_fan_top_1');
    const coolerPos = socketPositions.get('socket_cooler_cpu');
    const intake = airflow.top === 'intake';
    const fanY = fanPos?.y ?? 0.03;
    // One lane per top-fan socket (T1 authors two: socket_fan_top_1 / socket_fan_top_2).
    const fanLanesZ = [...socketPositions]
      .filter(([name]) => name.startsWith('socket_fan_top_'))
      .map(([, pos]) => pos.z)
      .sort((a, b) => a - b);
    if (fanLanesZ.length === 0) fanLanesZ.push(fanPos?.z ?? 0);

    const gpuX = -0.038 + spineDeltaX * 0.45;
    const cpuX = 0.038 + spineDeltaX * 0.45;
    const hasFanCooling = Boolean(selection.fan_top) || analysis.coolerRole === 'aio';
    const isAio = analysis.coolerRole === 'aio';

    if (topMounted && hasFanCooling) {
      for (const z of fanLanesZ) {
        for (const x of [gpuX, cpuX]) {
          const points: [number, number, number][] = [
            [x * 2.6, .095, z], [x, .115, z], [x, fanY - .036, z],
            [x, fanY, z], [x, fanY + .082, z],
          ];
          this.addCurve(intake ? points.reverse() : points, 0, isAio ? .98 : .85, 1, 1);
        }
      }
    } else if (intake) {
      if (hasFanCooling) {
        for (const laneZ of fanLanesZ) {
          for (const [sideX, sideOutX, zJitter] of [
            [gpuX, -0.108, -0.018],
            [gpuX, -0.108, 0.018],
            [cpuX, 0.108, -0.018],
            [cpuX, 0.108, 0.018],
          ] as [number, number, number][]) {
            const z = laneZ + zJitter;
            this.addCurve(
              [
                [sideOutX * 0.92, 0.008, z],
                [sideX * 0.88, Math.max(0.014, fanY - 0.012), z],
                [sideX, 0.095, z],
                [sideX * 1.12, 0.145, z],
                [sideOutX, 0.165, z],
              ],
              isAio ? 0.32 : 0.0,
              isAio ? 0.98 : 0.92,
              1.0,
              isAio ? 1.08 : 0.98
            );
          }
        }
      }
    } else {
      for (const laneZ of fanLanesZ) {
        for (const [sideInX, innerX, zJitter] of [
          [-0.112, gpuX, -0.02],
          [-0.112, gpuX, 0.02],
          [0.112, cpuX, -0.02],
          [0.112, cpuX, 0.02],
        ] as [number, number, number][]) {
          const z = laneZ + zJitter;
          if (hasFanCooling) {
            this.addCurve(
              [
                [sideInX, 0.155, z],
                [innerX * 1.15, 0.138, z],
                [innerX, 0.088, z],
                [innerX * 0.85, Math.max(0.018, fanY - 0.004), z],
                [sideInX * 1.05, 0.009, z],
              ],
              isAio ? 0.18 : 0.0,
              1.0,
              isAio ? 0.98 : 1.05,
              isAio ? 1.12 : 0.98
            );
          } else {
            this.addCurve(
              [
                [sideInX, 0.11, z],
                [innerX, 0.125, z],
                [innerX * 0.7, 0.18, z],
                [innerX * 0.5, 0.245, z],
              ],
              0.0,
              0.78,
              0.7,
              0.9
            );
          }
        }
      }
    }

    // CPU top-down radial swirl inside FormD T1 +X chamber
    if (coolerPos && analysis.coolerRole === 'top-down') {
      for (const [dy, dz] of [
        [0.036, 0.0],
        [-0.036, 0.0],
        [0.0, 0.038],
        [0.0, -0.038],
      ] as [number, number][]) {
        this.addCurve(
          [
            [coolerPos.x + 0.072, coolerPos.y, coolerPos.z],
            [coolerPos.x + 0.032, coolerPos.y, coolerPos.z],
            [coolerPos.x + 0.012, coolerPos.y + dy * 0.65, coolerPos.z + dz * 0.65],
            [coolerPos.x + 0.022, coolerPos.y + dy, coolerPos.z + dz],
          ],
          0.0,
          0.72,
          0.9,
          0.82
        );
      }
    }
  }

  private buildMergedStreamlineMesh(qualityTier: QualityTier, fanRpm: number): void {
    const tubularSegments = qualityTier === 'mobile' ? 14 : 20;
    const radialSegments = qualityTier === 'mobile' ? 4 : 5;
    const rand = mulberry32(42071);

    const tempGeos: Array<{
      geo: THREE.TubeGeometry;
      tempStart: number;
      tempEnd: number;
      seed: number;
      speed: number;
    }> = [];

    let totalVerts = 0;
    let totalIndices = 0;

    for (const sl of this.streamlines) {
      const geo = new THREE.TubeGeometry(
        sl.curve,
        tubularSegments,
        0.0024 * sl.radiusScale,
        radialSegments,
        false
      );
      totalVerts += geo.attributes.position.count;
      totalIndices += geo.index ? geo.index.count : geo.attributes.position.count;
      tempGeos.push({
        geo,
        tempStart: sl.tempStart,
        tempEnd: sl.tempEnd,
        seed: rand(),
        speed: sl.speedScale * (0.9 + rand() * 0.2),
      });
    }

    const positions = new Float32Array(totalVerts * 3);
    const aU = new Float32Array(totalVerts);
    const aTemp = new Float32Array(totalVerts);
    const aSeed = new Float32Array(totalVerts);
    const aSpeed = new Float32Array(totalVerts);
    const indices = new Uint32Array(totalIndices);

    let vOffset = 0;
    let iOffset = 0;

    for (const item of tempGeos) {
      const posAttr = item.geo.attributes.position;
      const uvAttr = item.geo.attributes.uv;
      const vCount = posAttr.count;

      positions.set(posAttr.array as Float32Array, vOffset * 3);
      for (let i = 0; i < vCount; i++) {
        const u = uvAttr ? uvAttr.getX(i) : 0.5;
        aU[vOffset + i] = u;
        aTemp[vOffset + i] = item.tempStart + (item.tempEnd - item.tempStart) * u;
        aSeed[vOffset + i] = item.seed;
        aSpeed[vOffset + i] = item.speed;
      }

      if (item.geo.index) {
        const idxArr = item.geo.index.array;
        for (let i = 0; i < idxArr.length; i++) {
          indices[iOffset + i] = idxArr[i] + vOffset;
        }
        iOffset += idxArr.length;
      } else {
        for (let i = 0; i < vCount; i++) {
          indices[iOffset + i] = vOffset + i;
        }
        iOffset += vCount;
      }

      vOffset += vCount;
      item.geo.dispose();
    }

    const merged = new THREE.BufferGeometry();
    merged.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    merged.setAttribute('aU', new THREE.BufferAttribute(aU, 1));
    merged.setAttribute('aTemp', new THREE.BufferAttribute(aTemp, 1));
    merged.setAttribute('aSeed', new THREE.BufferAttribute(aSeed, 1));
    merged.setAttribute('aSpeed', new THREE.BufferAttribute(aSpeed, 1));
    merged.setIndex(new THREE.BufferAttribute(indices, 1));

    const rpmNorm = Math.max(600, Math.min(2400, fanRpm)) / 1200;
    this.shaderMat = new THREE.ShaderMaterial({
      vertexShader: STREAMLINE_VERT,
      fragmentShader: STREAMLINE_FRAG,
      uniforms: {
        uCached: { value: false },
        uSceneDepth: { value: null },
        uTime: { value: this.elapsedSec },
        uRpmNorm: { value: rpmNorm },
      },
      transparent: true,
      depthWrite: false,
      toneMapped: false,
      fog: false,
      side: THREE.DoubleSide,
    });

    const mesh = new THREE.Mesh(merged, this.shaderMat);
    mesh.name = 'airflow_streamlines_merged';
    mesh.layers.set(1);
    mesh.renderOrder = 12;
    mesh.frustumCulled = false;
    this.group.add(mesh);
  }

  /**
   * Advances GPU streamline shader uniforms (0 allocations, 0 CPU loops).
   */
  public update(dtSec: number, fanRpm: number): void {
    if (!this.shaderMat) return;
    const rpmRatio = Math.max(600, Math.min(2400, fanRpm)) / 1200;
    this.elapsedSec += dtSec * rpmRatio;
    this.shaderMat.uniforms.uTime.value = this.elapsedSec;
    this.shaderMat.uniforms.uRpmNorm.value = rpmRatio;
  }
}
