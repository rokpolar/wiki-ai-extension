import * as THREE from 'three';
import { setRaycasterFromPointer } from '../assembly/socketManager';
import { objectIsPowerButton, type PowerButtonController } from '../simulation/systemPowerAndRgb';
import type { SocketId } from '../domain/types';

export interface Disposable {
  dispose(): void;
}

/**
 * Direct-manipulation handler (e.g. `InteractiveManipulationController`) that gets first
 * refusal on pointer events while enabled. `true` from a handler means "consumed".
 */
export interface InteractivePointerDelegate {
  isEnabled(): boolean;
  onPointerDown(event: PointerEvent): boolean;
  onPointerMove(event: PointerEvent): boolean;
  onPointerUp(event: PointerEvent): boolean;
  onPointerCancel(): void;
  onPointerLeave(): void;
}

/** Engine surface needed by canvas pointer interactions. */
export interface PointerControllerHost {
  domElement: HTMLCanvasElement;
  camera: THREE.PerspectiveCamera;
  scene: THREE.Scene;
  raycaster: THREE.Raycaster;
  isCapturing(): boolean;
  getCaseRoot(): THREE.Group;
  /** Empty when not comparing; otherwise `[primaryRoot, ...peerRoots]`. */
  getCompareRoots(): THREE.Group[];
  getPowerClick(): PowerButtonController | null;
  paintPowerLed(hover: boolean): void;
  socketsInteractive(): boolean;
  pickSocket(event: Pick<MouseEvent, 'clientX' | 'clientY'>): SocketId | null;
  getHoveredSocketId(): SocketId | null;
  /** Sets hover, refreshes overlay, fires hover callback. */
  setHoveredSocket(socketId: SocketId | null): void;
  clearHoveredSocket(): void;
  getSelectedSocketId(): SocketId | null;
  /** Sets selection and fires select callback. */
  selectSocket(socketId: SocketId | null): void;
  onCompareFocus(index: number): void;
  invalidate(): void;
  /** Optional direct-manipulation delegate; absent or disabled leaves behavior unchanged. */
  getInteractive?: () => InteractivePointerDelegate | null;
}

const CLICK_SLOP_PX = 5;

export class PointerInteractionController implements Disposable {
  private pointerDownPos: THREE.Vector2 | null = null;
  private comparePressPos: THREE.Vector2 | null = null;
  private activePointerId: number | null = null;
  /** Touch pointers currently down on the canvas. */
  private readonly activeTouchIds = new Set<number>();
  /** Set once a second finger lands; cleared when every finger has lifted. No clicks/drags meanwhile. */
  private multiTouchActive = false;
  private powerHover = false;
  private attached = false;

  constructor(private readonly host: PointerControllerHost) {}

  public isPowerHovered(): boolean {
    return this.powerHover;
  }

  public attach(): void {
    if (this.attached) return;
    const el = this.host.domElement;
    el.addEventListener('pointerdown', this.onPointerDown);
    el.addEventListener('pointermove', this.onPointerMove);
    el.addEventListener('pointerup', this.onPointerUp);
    el.addEventListener('pointerleave', this.onPointerLeave);
    el.addEventListener('pointercancel', this.onPointerCancel);
    this.attached = true;
  }

  public detach(): void {
    this.host.getInteractive?.()?.onPointerCancel();
    if (this.attached) {
      const el = this.host.domElement;
      el.removeEventListener('pointerdown', this.onPointerDown);
      el.removeEventListener('pointermove', this.onPointerMove);
      el.removeEventListener('pointerup', this.onPointerUp);
      el.removeEventListener('pointerleave', this.onPointerLeave);
      el.removeEventListener('pointercancel', this.onPointerCancel);
      this.attached = false;
    }
    this.host.domElement.style.cursor = '';
    this.pointerDownPos = null;
    this.comparePressPos = null;
    this.activePointerId = null;
    this.activeTouchIds.clear();
    this.multiTouchActive = false;
    this.powerHover = false;
  }

  /** Drop any in-flight click (multi-touch, cancelled gesture). */
  private cancelClick(): void {
    this.activePointerId = null;
    this.pointerDownPos = null;
    this.comparePressPos = null;
    this.host.getPowerClick()?.cancel();
  }

  public dispose(): void {
    this.detach();
  }

  public pointerHitsPower(event: PointerEvent): boolean {
    const { raycaster, domElement, camera } = this.host;
    if (!setRaycasterFromPointer(raycaster, domElement, camera, event)) return false;
    const targets: THREE.Object3D[] = [];
    this.host.getCaseRoot().traverse((node) => {
      if (node.userData?.isPowerButton || /^case_power_button$/i.test(node.name)) targets.push(node);
    });
    if (targets.length === 0) return false;
    return raycaster.intersectObjects(targets, true).some((hit) => objectIsPowerButton(hit.object));
  }

  private onPointerDown = (event: PointerEvent): void => {
    if (event.button !== 0 || this.host.isCapturing()) return;
    const isTouch = event.pointerType === 'touch';
    if (isTouch && event.pointerId !== undefined) this.activeTouchIds.add(event.pointerId);
    if (isTouch && (!event.isPrimary || this.activeTouchIds.size > 1 || this.activePointerId !== null)) {
      // A second finger turns the gesture into pinch/rotate: drop any drag (camera back) and no click for anyone.
      this.multiTouchActive = true;
      this.host.getInteractive?.()?.onPointerCancel();
      this.cancelClick();
      return;
    }
    const interactive = this.host.getInteractive?.();
    if (interactive?.isEnabled() && interactive.onPointerDown(event)) {
      this.cancelClick();
      return;
    }
    const powerClick = this.host.getPowerClick();
    this.activePointerId = event.pointerId ?? null;
    this.pointerDownPos = new THREE.Vector2(event.clientX, event.clientY);
    if (this.host.getCompareRoots().length) {
      this.comparePressPos = new THREE.Vector2(event.clientX, event.clientY);
    }
    powerClick?.pointerDown(event.clientX, event.clientY);
  };

  private onPointerMove = (event: PointerEvent): void => {
    if (this.host.isCapturing()) return;
    const interactive = this.host.getInteractive?.();
    const interactiveOn = Boolean(interactive?.isEnabled());
    // An active drag owns the pointer: skip socket / power hover entirely.
    if (interactiveOn && interactive!.onPointerMove(event)) return;
    if (event.pointerType === 'touch' || !this.host.getPowerClick()) return;
    if (interactiveOn && !this.host.socketsInteractive()) {
      // Manipulation mode drives cursor + hover; drop any stale power-LED hover.
      if (this.powerHover) {
        this.powerHover = false;
        this.host.paintPowerLed(false);
        this.host.invalidate();
      }
      return;
    }
    if (this.host.socketsInteractive()) {
      const socketHit = this.host.pickSocket(event);
      if (socketHit) {
        if (this.powerHover) {
          this.powerHover = false;
          this.host.paintPowerLed(false);
        }
        this.host.domElement.style.cursor = 'pointer';
        if (socketHit !== this.host.getHoveredSocketId()) {
          this.host.setHoveredSocket(socketHit);
          this.host.invalidate();
        }
        return;
      }
      this.host.clearHoveredSocket();
    }
    const hit = this.pointerHitsPower(event);
    if (hit === this.powerHover) return;
    this.powerHover = hit;
    this.host.domElement.style.cursor = hit ? 'pointer' : '';
    this.host.paintPowerLed(hit);
    this.host.invalidate();
  };

  private onPointerUp = (event: PointerEvent): void => {
    if (event.pointerType === 'touch' && event.pointerId !== undefined) this.activeTouchIds.delete(event.pointerId);
    if (this.multiTouchActive) {
      // Lifting fingers after a pinch must never select / click; re-arm once the last finger is up.
      if (this.activeTouchIds.size === 0) this.multiTouchActive = false;
      this.cancelClick();
      return;
    }
    const interactive = this.host.getInteractive?.();
    if (interactive?.isEnabled() && interactive.onPointerUp(event)) {
      this.cancelClick();
      return;
    }
    if (this.activePointerId !== null && event.pointerId !== this.activePointerId) return;
    this.activePointerId = null;
    const powerClick = this.host.getPowerClick();
    if (!powerClick || this.host.isCapturing() || event.button !== 0) return;
    const up = new THREE.Vector2(event.clientX, event.clientY);

    const press = this.comparePressPos;
    this.comparePressPos = null;
    const roots = this.host.getCompareRoots();
    if (press && roots.length && press.distanceTo(up) < CLICK_SLOP_PX) {
      this.focusCompareSlot(event, roots);
    }

    const down = this.pointerDownPos;
    this.pointerDownPos = null;
    const clicked = Boolean(down && down.distanceTo(up) < CLICK_SLOP_PX);
    if (clicked && this.host.socketsInteractive()) {
      const socketHit = this.host.pickSocket(event);
      if (socketHit) {
        powerClick.cancel();
        this.host.selectSocket(socketHit);
        return;
      }
    }
    const toggled = powerClick.pointerUp(event.clientX, event.clientY, this.pointerHitsPower(event));
    if (toggled) this.host.paintPowerLed(this.powerHover);
    else if (clicked && this.host.socketsInteractive() && this.host.getSelectedSocketId()) {
      this.host.selectSocket(null);
    }
  };

  private onPointerCancel = (event: PointerEvent): void => {
    if (event.pointerType === 'touch' && event.pointerId !== undefined) this.activeTouchIds.delete(event.pointerId);
    if (this.activeTouchIds.size === 0) this.multiTouchActive = false;
    this.host.getInteractive?.()?.onPointerCancel();
    // A stray cancel from an unrelated pointer must not eat the active pointer's click.
    if (this.activePointerId !== null && event.pointerId !== this.activePointerId) return;
    this.cancelClick();
  };

  private onPointerLeave = (): void => {
    this.host.getInteractive?.()?.onPointerLeave();
    this.activeTouchIds.clear();
    this.multiTouchActive = false;
    this.cancelClick();
    this.host.clearHoveredSocket();
    if (!this.powerHover) return;
    this.powerHover = false;
    this.host.domElement.style.cursor = '';
    this.host.paintPowerLed(false);
    this.host.invalidate();
  };

  private focusCompareSlot(event: PointerEvent, roots: THREE.Group[]): void {
    const { raycaster, domElement, camera, scene } = this.host;
    const rect = domElement.getBoundingClientRect();
    raycaster.setFromCamera(
      new THREE.Vector2(
        ((event.clientX - rect.left) * 2) / rect.width - 1,
        1 - ((event.clientY - rect.top) * 2) / rect.height
      ),
      camera
    );
    let obj: THREE.Object3D | null = raycaster.intersectObjects(roots, true)[0]?.object ?? null;
    while (obj && obj.parent !== scene) obj = obj.parent;
    if (obj?.visible) this.host.onCompareFocus(roots.indexOf(obj as THREE.Group));
  }
}
