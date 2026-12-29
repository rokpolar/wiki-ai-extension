import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, symlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { isCliEntry, modelBaseUrl, sameContent, verifyCommonJsLoader } from '../../scripts/ops/sync-models.mjs';

const SCRIPT_URL = new URL('../../scripts/ops/sync-models.mjs', import.meta.url);
const SECRET = 'EXISTING_SITE_SCRIPT_BODY';
const HOOK = "mw.loader.load('/build-studio/embed-loader.js?v=4');";

/** Runs the check against a fake executor, capturing the error, console output and commands. */
function check(t, result) {
  const calls = [];
  const output = [];
  for (const method of ['log', 'warn', 'error', 'info']) {
    t.mock.method(console, method, (...args) => output.push(args.join(' ')));
  }
  let error = null;
  try {
    verifyCommonJsLoader({ sshHost: 'fake-host' }, (cmd, args) => {
      calls.push([cmd, ...args].join(' '));
      return { status: 0, signal: null, stdout: '', stderr: '', ...result };
    });
  } catch (err) {
    error = err;
  }
  t.mock.restoreAll();

  // Invariants for every case: one read, no writes, no page content in anything user-visible.
  assert.equal(calls.length, 1);
  assert.match(calls[0], /^ssh .*fake-host .*run\.php getText 'MediaWiki:Common\.js'$/);
  assert.equal(calls.filter((c) => /\bedit(\.php)?\b/i.test(c)).length, 0);
  assert.doesNotMatch(calls[0], /2>|\|\||\|/, 'read errors must not be masked');
  const visible = [...output, error?.stack ?? '', JSON.stringify(error)].join('\n');
  assert.ok(!visible.includes(SECRET), 'page content leaked');
  return { error, output: output.join('\n') };
}

const readFailures = {
  'non-zero exit': { status: 1, stderr: SECRET },
  'ssh connection failure': { status: 255 },
  'non-zero exit despite a valid-looking body': { status: 1, stdout: `${SECRET}\n${HOOK}` },
  'spawn error': {
    status: null,
    error: Object.assign(new Error(`spawnSync ssh ENOENT ${SECRET}`), { code: 'ENOENT' }),
  },
  'killed by signal': { status: null, signal: 'SIGTERM' },
};
for (const [name, result] of Object.entries(readFailures)) {
  test(`read failure is reported as READ_FAILED: ${name}`, (t) => {
    const { error } = check(t, result);
    assert.equal(error?.code, 'READ_FAILED');
  });
}

for (const stdout of ['', ' \n\t\n']) {
  test(`empty page is reported as EMPTY_BODY: ${JSON.stringify(stdout)}`, (t) => {
    const { error } = check(t, { stdout });
    assert.equal(error?.code, 'EMPTY_BODY');
  });
}

const missingHooks = {
  'unrelated script': `var x = '${SECRET}';`,
  'line comment': `var x = '${SECRET}';\n// ${HOOK}`,
  'block comment': `/* ${SECRET}\n${HOOK}\n*/`,
};
for (const [name, stdout] of Object.entries(missingHooks)) {
  test(`missing loader is reported as LOADER_MISSING with guidance: ${name}`, (t) => {
    const { error } = check(t, { stdout });
    assert.equal(error?.code, 'LOADER_MISSING');
    assert.ok(error.message.includes(HOOK));
    assert.match(error.message, /keep the existing content/);
  });
}

const presentHooks = {
  'single quotes': HOOK,
  'double quotes, no version': 'mw.loader.load("/build-studio/embed-loader.js");',
  'after a comment and a URL': `/* 3D */ var u = 'https://example.org/*'; ${HOOK} // done`,
};
for (const [name, hook] of Object.entries(presentHooks)) {
  test(`loader present passes: ${name}`, (t) => {
    const { error, output } = check(t, { stdout: `var x = '${SECRET}';\n${hook}\n` });
    assert.equal(error, null);
    assert.match(output, /ACTIVE/);
  });
}

test('script contains no MediaWiki edit command', () => {
  assert.doesNotMatch(readFileSync(SCRIPT_URL, 'utf-8'), /run\.php\s+edit\b|edit\.php/);
});

test('isCliEntry is true only for the script itself, including through a symlink', () => {
  const scriptPath = fileURLToPath(SCRIPT_URL);
  const dir = mkdtempSync(join(tmpdir(), 'sync-models-'));
  try {
    const link = join(dir, 'link.mjs');
    symlinkSync(scriptPath, link);
    assert.equal(isCliEntry(SCRIPT_URL.href, scriptPath), true);
    assert.equal(isCliEntry(SCRIPT_URL.href, link), true);
    assert.equal(isCliEntry(SCRIPT_URL.href, fileURLToPath(import.meta.url)), false);
    assert.equal(isCliEntry(SCRIPT_URL.href, join(dir, 'missing.mjs')), false);
    assert.equal(isCliEntry(SCRIPT_URL.href, undefined), false);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('models load from the site unless an R2 release is named', () => {
  const urls = { r2Domain: 'https://cdn.example', siteUrl: 'https://site.example' };
  assert.equal(modelBaseUrl({ ...urls, release: null }), 'https://site.example/build-studio');
  assert.equal(modelBaseUrl({ ...urls, release: 'v13' }), 'https://cdn.example/releases/v13');
});

test('a release file counts as unchanged only when its MD5 matches', () => {
  assert.equal(sameContent('"900150983cd24fb0d6963f7d28e17f72"', 'abc'), true);
  assert.equal(sameContent('"900150983cd24fb0d6963f7d28e17f72"', 'abd'), false);
  assert.equal(sameContent('"900150983cd24fb0d6963f7d28e17f72-2"', 'abc'), false);
  assert.equal(sameContent(null, 'abc'), false);
});
