import * as THREE from 'three';
import { expect, it } from 'vitest';
import { findSandboxSocket } from '../../src/engine/assembly/hardwareMounter';
import { extractSocketFrames } from '../../src/engine/assembly/matingSystem';

function sockets(...names: string[]) {
  const root = new THREE.Group();
  for (const name of names) {
    const marker = new THREE.Object3D();
    marker.name = name;
    marker.userData = { role: 'socket', mountInterface: name.startsWith('socket_rad_') ? 'rad.240.v1' : 'cooler.cpu.v1' };
    root.add(marker);
  }
  const frames = extractSocketFrames(root);
  return new Map([...frames].map(([id, frame]) => [id, { frame }])) as unknown as Parameters<typeof findSandboxSocket>[0];
}

it('previews an AIO radiator on the case and its waterblock on the CPU', () => {
  const both = sockets('socket_cooler_cpu', 'socket_rad_top');
  expect(findSandboxSocket(both, 'cooler', true)?.socketId).toBe('socket_rad_top');
  expect(findSandboxSocket(both, 'cooler')?.socketId).toBe('socket_cooler_cpu');
  expect(findSandboxSocket(sockets('socket_cooler_cpu'), 'cooler', true)).toBeNull();
});
