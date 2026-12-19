// Native LP-P8 and T1 CAD exports use axis-aligned, quantized positions.
// Move the aperture edges together with their bevels, preserving vents and fasteners.
import { activeScene } from './datum-lib.mjs';

// B850-I plated mounting rings, measured in the board's X/Z plane (mm).
// The rear pair is staggered to clear the integrated I/O assembly.
export function itxPosts([, y, z], direction) {
  return [[165, 6.35], [165, 163.8], [33, 6.35], [10.2, 163.8]]
    .map(([depth, across]) => [y + direction * across, z + depth]);
}

function reshape(editor, node, transform) {
  const id = editor.json.meshes[node.mesh].primitives[0].attributes.POSITION;
  const accessor = editor.json.accessors[id];
  if (accessor.componentType !== 5122 || !accessor.normalized || node.rotation) {
    throw new Error('Unexpected panel quantization: ' + node.name);
  }
  const positions = editor.readAccessor(id);
  const [sx, sy] = node.scale.map(v => v * 1000 / 32767);
  const cy = node.translation[1] * 1000 + 6; // case floor shift
  for (let i = 0; i < positions.length; i += 3) {
    const [x, y] = transform(positions[i] * sx, positions[i + 1] * sy + cy);
    positions[i] = Math.round(x / sx);
    positions[i + 1] = Math.round((y - cy) / sy);
  }
  editor.writeAccessor(id, positions);
}

export function fitRearPanel(editor, file, sockets) {
  const board = sockets.find(s => s.name === 'socket_mobo_itx').translation.map(v => v * 1000);
  const j = editor.json;
  const part = prefix => j.nodes.find(n => n.name?.startsWith(prefix));
  if (file === 'LP-P8.glb') {
    // Allow the rear M.2 connector (4.36 mm) behind the PCB.
    part('C05').translation = [.078, .142, -.067];
    for (const [i, [y, z]] of itxPosts(board, -1).entries()) {
      const post = part('M0' + (i + 1));
      post.translation = [.07407, (y - 6) / 1000, z / 1000];
      post.scale[0] = .00243;
    }
    reshape(editor, part('P07'), (x, y) => {
      // Clear MSI's upper connector row and the 45 x 159 mm shield rim.
      if (Math.abs(x) < 72 && y > 67 && y < 71) y += 2.85;
      if (x > 26 && x < 74 && y > 73 && y < 234) {
        x += Math.sign(x - 50) * 1.5;
        y += y < 153 ? -.32 : .85;
      }
      return [x, y];
    });
  } else if (file === 'T1.glb') {
    // Side flanges outside the full 120 mm fan envelope. The inverted
    // radiator bolts to the recessed perforated panel, below the spine.
    for (const [prefix, x] of [['A01', -62.5], ['A02', 62.5], ['C02', 62.5]]) {
      const rail = part(prefix);
      rail.translation[0] = x / 1000;
      rail.scale[0] *= prefix === 'C02' ? 4.8 / 7 : 4.8 / 13;
    }
    // The three removable slot blanks otherwise cover the installed card.
    const scene = activeScene(j);
    scene.nodes = scene.nodes.filter(i => !/^R0[456] /.test(j.nodes[i].name));
    reshape(editor, part('R01'), (x, y) => {
      // Compress the vent strip above the inlet to keep the board below the lid.
      if (y > 39 && y < 55) y = 39 + (y - 39) * .4;
      else if (Math.abs(x) < 59 && y > 55 && y < 213) {
        y += y < 134 ? -9.5 : 0;
        x *= 1.02;
      }
      return [x, y];
    });
    const frame = part('R03');
    // Keep the expanded lip within the signed normalized accessor range.
    frame.translation[1] -= .0065;
    frame.scale[1] *= 1.08;
    reshape(editor, frame, (x, y) => [x > 30 && x < 55 ? x + 5.5 : x, y]);
    const posts = itxPosts(board, 1);
    const rail = part('C04');
    rail.translation[1] = (posts[0][0] - 6) / 1000;
    const upper = structuredClone(rail);
    upper.name += ' upper';
    upper.translation[1] = (posts[1][0] - 6) / 1000;
    scene.nodes.push(j.nodes.push(upper) - 1);
    for (const [i, [y, z]] of posts.entries()) {
      const post = part('C0' + (i + 6));
      post.scale[0] = .00375;
      post.translation = [.00775, (y - 6) / 1000, z / 1000];
    }
  }
  editor.prune();
}
