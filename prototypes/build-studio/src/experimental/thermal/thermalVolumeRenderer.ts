import * as THREE from 'three';
import type { QualityTier } from '../../engine/domain/types';
import type {
  ThermalZoneReading,
  ThermalHotspot,
  ThermalSimulationConfig,
  Vec3,
  VoxelFieldVolume,
} from './thermalTypes';

const thermalShader = `
  uniform highp sampler3D uField;
  uniform float uOpacity, uThreshold;
  out vec4 fragColor;
  vec4 sampleHeat(vec3 p) {
    float v = texture(uField, p).r;
    vec3 color = mix(vec3(56,189,248), vec3(251,191,36), smoothstep(0.0,0.48,v));
    color = mix(color, vec3(249,115,22), smoothstep(0.48,0.74,v));
    color = mix(color, vec3(239,68,68), smoothstep(0.74,1.0,v));
    return vec4(color / 255.0, uOpacity * smoothstep(uThreshold,uThreshold+0.12,v));
  }
`;

function material(vertex: string, fragment: string, side: THREE.Side) {
  return new THREE.ShaderMaterial({
    glslVersion: THREE.GLSL3,
    side,
    transparent: true,
    depthTest: true,
    depthWrite: false,
    toneMapped: false,
    uniforms: {
      uField: { value: null },
      uOpacity: { value: 0 },
      uThreshold: { value: 0 },
      uSteps: { value: 36 },
      uAxis: { value: 0 },
      uPosition: { value: 0 },
    },
    vertexShader: vertex,
    fragmentShader: thermalShader + fragment,
  });
}

function volumeMaterial() {
  return material(
    `
    out vec3 origin, ray;
    void main() {
      origin = (inverse(modelMatrix) * vec4(cameraPosition,1.0)).xyz;
      ray = position - origin;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0);
    }
  `,
    `
    in vec3 origin, ray;
    uniform int uSteps;
    void main() {
      vec3 d = normalize(ray);
      vec3 inv = mix(vec3(-1.0),vec3(1.0),greaterThanEqual(d,vec3(0.0))) / max(abs(d),vec3(1e-7));
      vec3 a = (-0.5-origin)*inv, b = (0.5-origin)*inv;
      vec3 lo = min(a,b), hi = max(a,b);
      float start = max(0.0,max(lo.x,max(lo.y,lo.z)));
      float endT = min(hi.x,min(hi.y,hi.z));
      if (endT <= start) discard;
      float dt = (endT-start)/float(uSteps);
      vec4 sum = vec4(0.0);
      for (int i=0; i<uSteps; ++i) {
        vec4 s = sampleHeat(origin + (start+(float(i)+0.5)*dt)*d + 0.5);
        float weight = (1.0-sum.a)*s.a*dt*2.5;
        sum += vec4(s.rgb,1.0)*weight;
      }
      if (sum.a < 0.001) discard;
      fragColor = vec4(sum.rgb/sum.a,sum.a);
    }
  `,
    THREE.BackSide,
  );
}

function sliceMaterial() {
  return material(
    `
    out vec2 coord;
    void main() {
      coord = uv;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0);
    }
  `,
    `
    in vec2 coord;
    uniform int uAxis;
    uniform float uPosition;
    void main() {
      vec3 p = uAxis == 0 ? vec3(uPosition,coord.y,1.0-coord.x)
             : uAxis == 1 ? vec3(coord.x,uPosition,1.0-coord.y)
             : vec3(coord,uPosition);
      vec2 edge = min(coord,1.0-coord) / max(fwidth(coord),vec2(1e-6));
      float frame = 1.0-smoothstep(0.5,1.5,min(edge.x,edge.y));
      fragColor = mix(sampleHeat(p),vec4(1.0,1.0,1.0,uOpacity*0.65),frame);
    }
  `,
    THREE.DoubleSide,
  );
}

export class ThermalVolumeRenderer {
  public readonly group = new THREE.Group();
  private readonly cube = new THREE.Mesh(new THREE.BoxGeometry(), volumeMaterial());
  private readonly slice = new THREE.Mesh(new THREE.PlaneGeometry(), sliceMaterial());
  private readonly markers = Array.from({ length: 3 }, () => {
    const marker = new THREE.Mesh(
      new THREE.SphereGeometry(0.005, 12, 8),
      new THREE.MeshBasicMaterial({
        color: 0xffcc83,
        transparent: true,
        opacity: 0.8,
        depthTest: false,
        depthWrite: false,
        toneMapped: false,
      }),
    );
    marker.renderOrder = 15;
    marker.visible = false;
    return marker;
  });
  private texture?: THREE.Data3DTexture;
  private bytes = new Uint8Array(0);
  private version?: number;
  private zoneKey = '';

  constructor() {
    this.group.name = 'thermal_heatmap_root';
    this.group.visible = false;
    this.cube.renderOrder = 12;
    this.slice.renderOrder = 13;
    this.slice.material.forceSinglePass = true;
    this.group.add(this.cube, this.slice, ...this.markers);
    for (const mesh of this.group.children) mesh.raycast = () => {};
  }

  private ensureTexture(nx: number, ny: number, nz: number) {
    const image = this.texture?.image;
    if (image && image.width === nx && image.height === ny && image.depth === nz) return;
    this.texture?.dispose();
    this.bytes = new Uint8Array(nx * ny * nz);
    const texture = new THREE.Data3DTexture(this.bytes, nx, ny, nz);
    texture.format = THREE.RedFormat;
    texture.type = THREE.UnsignedByteType;
    texture.minFilter = texture.magFilter = THREE.LinearFilter;
    texture.wrapS = texture.wrapT = texture.wrapR = THREE.ClampToEdgeWrapping;
    this.texture = texture;
    this.version = undefined;
    this.zoneKey = '';
  }

  syncVolume(
    volume: VoxelFieldVolume,
    config: ThermalSimulationConfig,
    hotspots: readonly ThermalHotspot[],
    tier: QualityTier,
  ) {
    const { nx, ny, nz, version, deltaT, maxScaleDeltaC } = volume;
    this.ensureTexture(nx, ny, nz);
    if (this.version !== version) {
      const scale = 255 / Math.max(1e-6, maxScaleDeltaC);
      for (let i = 0; i < this.bytes.length; i++) {
        this.bytes[i] = Math.round(THREE.MathUtils.clamp(deltaT[i] * scale, 0, 255));
      }
      this.version = version;
      this.zoneKey = '';
      this.texture!.needsUpdate = true;
    }
    this.syncDisplay(volume.boundsMin, volume.boundsMax, hotspots, config, tier);
  }

  syncZoneFallback(
    min: Vec3,
    max: Vec3,
    hotspots: readonly ThermalHotspot[],
    config: ThermalSimulationConfig,
    tier: QualityTier,
    zones: readonly ThermalZoneReading[] = [],
  ) {
    const peak = Math.max(1, ...hotspots.map((h) => h.deltaC), ...zones.map((z) => z.deltaC));
    this.updateFromZones(zones, hotspots, min, max, peak);
    this.syncDisplay(min, max, hotspots, config, tier);
  }

  private updateFromZones(
    zones: readonly ThermalZoneReading[],
    hotspots: readonly ThermalHotspot[],
    min: Vec3,
    max: Vec3,
    peak: number,
  ) {
    // Each zone has a case-local hotspot, including the exhaust.
    const samples = hotspots.map((h) => ({
      positionNormalized: h.worldPosition.map((v, k) =>
        max[k] > min[k] ? (v - min[k]) / (max[k] - min[k]) : h.positionNormalized[k],
      ),
      deltaC: zones.find((z) => z.id === h.zone)?.deltaC ?? h.deltaC,
    }));
    const n = 12;
    this.ensureTexture(n, n, n);
    const key = JSON.stringify([samples, peak]);
    if (this.zoneKey !== key) {
      for (let i = 0; i < this.bytes.length; i++) {
        const x = ((i % n) + 0.5) / n;
        const y = ((Math.floor(i / n) % n) + 0.5) / n;
        const z = (Math.floor(i / (n * n)) + 0.5) / n;
        let heat = 0,
          weight = 0;
        for (const {
          positionNormalized: [a, b, c],
          deltaC,
        } of samples) {
          const w = Math.exp(-10 * ((x - a) ** 2 + (y - b) ** 2 + (z - c) ** 2));
          heat += w * deltaC;
          weight += w;
        }
        this.bytes[i] = Math.round((255 * heat) / (peak * Math.max(1, weight)));
      }
      this.zoneKey = key;
      this.version = undefined;
      this.texture!.needsUpdate = true;
    }
  }

  private syncDisplay(
    min: Vec3,
    max: Vec3,
    hotspots: readonly ThermalHotspot[],
    config: ThermalSimulationConfig,
    tier: QualityTier,
  ) {
    const { cube, slice } = this;
    const size = cube.scale.fromArray(max).sub(cube.position.fromArray(min));
    cube.position.addScaledVector(size, 0.5);
    const axis = ['x', 'y', 'z'].indexOf(config.sliceAxis);
    slice.visible = axis >= 0;
    if (slice.visible) {
      const t = THREE.MathUtils.clamp(config.slicePosition, 0, 1);
      slice.position.copy(cube.position).setComponent(axis, THREE.MathUtils.lerp(min[axis], max[axis], t));
      slice.rotation.set(axis === 1 ? -Math.PI / 2 : 0, axis === 0 ? Math.PI / 2 : 0, 0);
      slice.scale.set(axis === 0 ? size.z : size.x, axis === 1 ? size.z : size.y, 1);
      slice.material.uniforms.uAxis.value = axis;
      slice.material.uniforms.uPosition.value = t;
    }
    for (const mesh of [cube, slice]) {
      const u = mesh.material.uniforms;
      u.uField.value = this.texture;
      u.uThreshold.value = config.heatmapThreshold;
      u.uOpacity.value = config.heatmapOpacity * (mesh === cube && slice.visible ? 0.25 : 1);
      u.uSteps.value = tier === 'mobile' ? 24 : 36;
    }
    const sorted = [...hotspots].sort((a, b) => b.deltaC - a.deltaC);
    this.markers.forEach((marker, i) => {
      marker.visible = sorted[i]?.deltaC >= 2;
      if (marker.visible) marker.position.fromArray(sorted[i].worldPosition);
    });
    this.setVisible(config.showHeatmap);
  }

  setVisible(visible: boolean) {
    this.group.visible = visible;
  }

  dispose() {
    this.group.removeFromParent();
    this.group.clear();
    this.texture?.dispose();
    for (const mesh of [this.cube, this.slice, ...this.markers]) {
      mesh.geometry.dispose();
      mesh.material.dispose();
    }
  }
}
