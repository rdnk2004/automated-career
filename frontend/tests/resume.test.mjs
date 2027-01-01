import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

let vite, api, analysisApi, resumeApi;
before(async () => {
  vite = await createServer({
    configFile: false, envFile: false,
    resolve: { alias: { '@': fileURLToPath(new URL('../src', import.meta.url)) } },
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  });
  ({ api } = await vite.ssrLoadModule('/src/services/api.ts'));
  ({ analysisApi } = await vite.ssrLoadModule('/src/services/analysisApi.ts'));
  ({ resumeApi } = await vite.ssrLoadModule('/src/services/resumeApi.ts'));
});
after(async () => { await vite.close(); });

test('export sends only the current editor content and role', async () => {
  let payload;
  api.defaults.adapter = async (config) => {
    payload = JSON.parse(config.data);
    throw new Error('Stop before download');
  };
  await assert.rejects(analysisApi.exportResumePdf('Student. SQL only.', 'Analyst'), /Stop before download/);
  assert.deepEqual(payload, { raw_text: 'Student. SQL only.', target_role: 'Analyst' });
});

test('empty documents cannot download a stand-in resume', async () => {
  api.defaults.adapter = async () => { throw new Error('Unexpected request'); };
  await assert.rejects(analysisApi.exportResumePdf('   ', 'Analyst'), /content/i);
});

test('a vaulted resume review is scoped to the requested city including all locations', async () => {
  api.defaults.adapter = async (config) => ({ data: api.getUri(config), config, status: 200, headers: {} });
  for (const city of ['Kochi', '']) {
    const url = new URL(await resumeApi.analyzeWithDestroyer('demo', city));
    assert.equal(url.searchParams.get('location'), city);
  }
});

test('career reviews use the chosen market even if a scheduled search ran later', async () => {
  api.defaults.adapter = async config => ({
    data: JSON.parse(config.data), config, status: 200, headers: {},
  });
  for (const location of ['Kochi', '']) {
    const actual = await analysisApi.synthesize('Data Analyst', location);
    assert.equal(actual.location, location);
    assert.equal((await analysisApi.analyzeLinkedIn('Data Analyst', location)).location, location);
    assert.equal((await analysisApi.analyzeResume('SQL projects', 'Data Analyst', location)).location, location);
  }
});
