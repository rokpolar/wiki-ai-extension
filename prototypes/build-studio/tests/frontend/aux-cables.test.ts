import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { buildAuxCables, chassisObstacles, type AuxCables } from '../../src/engine/assembly/auxCables';
import { renderedRouteFits, type CableRoute } from '../../src/engine/assembly/cableRouter3D';
import { createCableMaterials } from '../../src/engine/assembly/cableStyles';
import type { CaseId } from '../../src/engine/domain/types';
import { cableScene, meshesOf, type CableScene } from './cable-scene';

const materials = createCableMaterials('carbon-black');
const build = ({ context, mounted, caseParts }: CableScene): AuxCables => buildAuxCables({
  context, caseParts, obstacles: context.obstacles!, previous: [],
  mounted: new Map([...mounted].map(([socket, entry]) => [socket, entry.group])),
}, materials);

function expectClear(scene: CableScene, { group }: AuxCables) {
  const { context, caseParts } = scene;
  const obstacles = [...context.obstacles!, ...chassisObstacles(context, caseParts)];
  const earlier: CableRoute[] = [];
  for (const lead of group.children) {
    const route = lead.userData.route as CableRoute;
    const wires = lead.children.find(c => c.name === 'aux_wires')!;
    expect(renderedRouteFits(wires, route, context.caseBox, obstacles, earlier), lead.name).toBe(true);
    for (const plug of lead.children.filter(c => c !== wires)) {
      expect(renderedRouteFits(plug, route, context.caseBox, obstacles.filter(o => o.key !== 'mobo'), earlier), lead.name).toBe(true);
    }
    earlier.push(route);
  }
}

describe('fan, pump and front-panel leads', () => {
  it('daisy-chains the fans of a zone down to one board header', async () => {
    const scene = await cableScene('fractal-design-meshify-2');
    const aux = build(scene);
    const fans = aux.group.children.filter(c => c.name.startsWith('aux_fan_top_'));
    expect(fans.map(c => c.name)).toEqual(['aux_fan_top_1', 'aux_fan_top_2', 'aux_fan_top_3']);
    // Only the first fan of the chain plugs into the board.
    expect(fans.map(c => c.children.some(n => n.name === 'aux_header_plug'))).toEqual([true, false, false]);
    const hosts = fans.map(c => (c.userData.route as CableRoute).ports.map(p => p.host));
    expect(hosts[0][1]).toBe('mobo');
    expect(hosts[1]).toContain(hosts[0][0]);
    expect(hosts[2]).toContain(hosts[1][0]);
    expectClear(scene, aux);
  }, 30_000);

  it('takes a PWM lead from the mounted air cooler frame to the board', async () => {
    const scene = await cableScene('fractal-design-terra');
    const aux = build(scene);
    const lead = aux.group.getObjectByName('aux_cpu_fan')!;
    expect(lead.userData.route.ports.map((p: {host: string}) => p.host)).toEqual(['cooler', 'mobo']);
    expectClear(scene, aux);
  }, 30_000);

  it('connects the pump head and radiator fan of an AIO', async () => {
    const scene = await cableScene('dan-a4-h2o');
    const aux = build(scene);
    expect(aux.group.children.map(c => c.name)).toContain('aux_pump_lead');
    expect(aux.group.children.some(c => c.name.startsWith('aux_fan_radiator'))).toBe(true);
    expectClear(scene, aux);
  }, 30_000);

  it.each(['lp-p8', 'ncase-m2-round', 'formd-t1'] as CaseId[])('runs the front harness to the board in %s', async caseId => {
    const scene = await cableScene(caseId);
    const aux = build(scene);
    const front = aux.group.children.find(c => c.name === 'aux_front_panel')!;
    expect(front).toBeDefined();
    const [start, end] = (front.userData.route as CableRoute).ports;
    expect(start.host).toBe('front_io');
    expect(end.host).toBe('mobo');
    expect(start.position.z).toBeGreaterThan(end.position.z);
    expectClear(scene, aux);
  }, 30_000);

  it('uses thin leads on the shared matte-black material and copes with an empty case', async () => {
    const scene = await cableScene('lp-p8');
    const aux = build(scene);
    for (const lead of aux.group.children) {
      const wires = meshesOf(lead).filter(m => m.name === 'aux_wires');
      expect(wires).toHaveLength(1);
      expect(wires[0].material).toBe(materials.lead);
      expect((lead.userData.route as CableRoute).radius).toBeLessThan(.0025);
    }
    const empty: CableScene = { ...scene, context: { ...scene.context, mountedHardware: new Map() }, mounted: new Map() };
    expect(build(empty).group.children).toHaveLength(0);
  }, 30_000);

  it('turns chassis surfaces into tight obstacles instead of one filled box', () => {
    const shell = new THREE.Mesh(new THREE.BoxGeometry(.2, .2, .2));
    const post = new THREE.Mesh(new THREE.BoxGeometry(.01, .2, .01));
    post.position.set(.05, 0, .05);
    const caseRoot = new THREE.Group().add(shell, post);
    caseRoot.updateMatrixWorld(true);
    const caseBox = new THREE.Box3().setFromObject(shell).expandByScalar(-.006);
    const boxes = chassisObstacles({ caseRoot, caseBox, mountedHardware: new Map() }, [shell, post]).map(o => o.box);
    const inside = (x: number, y: number, z: number) => boxes.some(b => b.containsPoint(new THREE.Vector3(x, y, z)));
    expect(inside(.045, 0, .05)).toBe(true);
    expect(inside(0, 0, 0)).toBe(false);
    expect(inside(-.09, .05, -.09)).toBe(false);
  });
});
