import type { AirflowParticleSystem } from '../simulation/airflowParticles';
import * as THREE from 'three';
import { FullScreenQuad } from 'three/addons/postprocessing/Pass.js';

/** Static scene (including arrows) in display space, with resolved hardware depth. */
export class AirflowFrameCache {
  private readonly target: THREE.WebGLRenderTarget;
  private readonly copy: FullScreenQuad;
  private valid = false;

  /**
   * @param multisampled Off when `bake` supplies an already antialiased image: a multisampled target would only
   * cost memory and one more resolve for every step of the bake.
   */
  constructor(renderer: THREE.WebGLRenderer, readonly multisampled = true) {
    const gl = renderer.getContext();
    const { width, height } = renderer.domElement;
    const depth = new THREE.DepthTexture(width, height, THREE.UnsignedIntType);
    this.target = new THREE.WebGLRenderTarget(width, height, {
      depthTexture: depth,
      samples: multisampled ? gl.getParameter(gl.SAMPLES) : 0,
      minFilter: THREE.NearestFilter,
      magFilter: THREE.NearestFilter,
      colorSpace: THREE.SRGBColorSpace,
      internalFormat: 'RGBA8',
    });
    // Three r176 uses this flag for display targets: same AgX + sRGB shaders as
    // the canvas. Explicit RGBA8 prevents a second hardware sRGB conversion.
    Object.assign(this.target, { isXRRenderTarget: true });
    this.copy = new FullScreenQuad(new THREE.ShaderMaterial({
      uniforms: { colorBuffer: { value: this.target.texture } },
      depthTest: false,
      depthWrite: false,
      blending: THREE.NoBlending,
      toneMapped: false,
      vertexShader: 'void main() { gl_Position = vec4(position.xy, 0., 1.); }',
      fragmentShader: `
        uniform sampler2D colorBuffer;
        void main() {
          ivec2 p = ivec2(gl_FragCoord.xy);
          gl_FragColor = texelFetch(colorBuffer, p, 0);
        }`,
    }));
  }

  invalidate(): void {
    this.valid = false;
  }

  render(
    renderer: THREE.WebGLRenderer,
    scene: THREE.Scene,
    camera: THREE.Camera,
    system: AirflowParticleSystem,
    /** Draws the static scene (display colour + depth) into the cache instead of a direct render. */
    bake?: (target: THREE.WebGLRenderTarget) => void
  ): void {
    const particles = system.group;
    if (!this.valid) {
      particles.visible = false;
      try {
        if (bake) {
          bake(this.target);
        } else {
          renderer.setRenderTarget(this.target);
          renderer.render(scene, camera);
        }
        this.valid = true;
      } finally {
        renderer.setRenderTarget(null);
        particles.visible = true;
      }
    }
    // Render only the particle subtree. The bake already updated its ancestor matrices.
    const autoClear = renderer.autoClear;
    try {
      renderer.autoClear = false;
      this.copy.render(renderer);
      system.setSceneDepth(this.target.depthTexture);
      renderer.render(particles, camera);
    } finally {
      system.setSceneDepth(null);
      renderer.autoClear = autoClear;
    }
  }

  dispose(): void {
    this.copy.material.dispose();
    this.copy.dispose();
    this.target.depthTexture?.dispose();
    this.target.dispose();
  }
}
