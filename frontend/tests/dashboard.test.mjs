import { after, before, test } from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { StaticRouter } from 'react-router-dom/server.js';
import { createServer } from 'vite';

const root = fileURLToPath(new URL('../', import.meta.url));
let vite;
let Dashboard;
let state;
let store;

before(async () => {
  const entries = new Map();
  globalThis.localStorage = {
    getItem: (key) => entries.get(key) ?? null,
    setItem: (key, value) => entries.set(key, value),
    removeItem: (key) => entries.delete(key),
  };
  // Keep the actual components, store and router. Supply deterministic query results
  // at the API boundary so rendering never triggers a real audit or a network call.
  vite = await createServer({
    root, configFile: false, envFile: false,
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
    esbuild: { jsx: 'automatic' },
    resolve: { alias: { '@': root + 'src' } },
    plugins: [{
      name: 'dashboard-test-data',
      enforce: 'pre',
      resolveId(id) {
        // SSR normally reads Zustand's immutable initial state. Mirror a mounted
        // browser's current values when re-rendering after a user action.
        if (id.endsWith('/stores/settingsStore')) return 'virtual:settings';
        if (id.endsWith('/hooks/useAnalysis')) return 'virtual:analysis';
      },
      load(id) {
        if (id === 'virtual:settings') return 'import { useSettingsStore as store } from "/src/stores/settingsStore.ts"; export const useSettingsStore = store.getState;';
        if (id === 'virtual:analysis') return `
          export const state = {};
          export const useCareerScore = () => state.latest;
          export const useRefreshCareerScore = () => state.refresh;
          export const useScoreHistory = () => state.history;
          export const useCareerMetrics = () => state.metrics;
        `;
      },
    }],
  });
  store = (await vite.ssrLoadModule('/src/stores/settingsStore.ts')).useSettingsStore;
  ({ state } = await vite.ssrLoadModule('virtual:analysis'));
  ({ default: Dashboard } = await vite.ssrLoadModule('/src/pages/Dashboard.tsx'));
});

after(async () => { await vite?.close(); delete globalThis.localStorage; });

const score = {
  linkedin: 50, github: 43, resume: 0, overall: 31, weekly_actions: ['Improve the README'],
  snapshotted_at: '2026-03-11T13:00:00Z', resume_title: 'Analytics CV',
};
const snapshot = { snapshotted_at: score.snapshotted_at, overall_score: score.overall };

function render(overrides = {}) {
  Object.assign(state, {
    latest: { data: score }, refresh: {}, metrics: {},
    history: { data: { snapshots: [snapshot] } }, ...overrides,
  });
  return renderToStaticMarkup(createElement(StaticRouter, { location: '/' }, createElement(Dashboard)))
    .replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
}

test('first score preserves zero and names the resume without inventing a trend', () => {
  const text = render();
  assert.doesNotMatch(text, /\+\d+ pts|initial baseline|Baseline Mode|Engine Online|Interview Ready/i);
  assert.match(text, /0 \/ 100/);
  assert.match(text, /AI estimate/i);
  assert.match(text, /Analytics CV/);
  assert.match(text, /Improve the README/);
  assert.match(text, /another audit/i);
});

test('a missing snapshot explains required sources without claiming a result', () => {
  const text = render({ latest: { data: null } });
  assert.doesNotMatch(text, /\/ 100|Indeed|continually evaluating/i);
  assert.match(text, /profile/i);
  assert.match(text, /public repos/i);
  assert.match(text, /resume/i);
  assert.match(text, /matching job/i);
});

test('read failures are distinct from missing data', () => {
  const text = render({ latest: { error: new Error('Network error'), isError: true } });
  assert.match(text, /retry/i);
  assert.doesNotMatch(text, /no .*snapshot/i);
});

test('failed audit keeps previous estimate identifiable and explains missing input', () => {
  const text = render({ refresh: {
    isError: true, variables: 'AI Engineer',
    error: { isAxiosError: true, response: { status: 422, data: { detail: 'Save a resume for AI Engineer.' } } },
  } });
  assert.match(text, /Save a resume for AI Engineer/);
  assert.match(text, /Analytics CV/);
});

test('the chart presents only comparable change, including zero and negative values', () => {
  const history = { data: { snapshots: [{ ...snapshot, snapshotted_at: '2026-03-04T12:00:00Z' }, snapshot] } };
  for (const delta of [0, -3, 1]) {
    const text = render({ history, metrics: { data: {
      previous_overall: 31 - delta, current_overall: 31, delta_7d: delta, snapshotted_at: score.snapshotted_at,
    } } });
    assert.ok(text.includes(`${delta > 0 ? '+' : ''}${delta} pts`), text);
  }
  const unknown = render({ history, metrics: { data: { previous_overall: null, delta_7d: null } } });
  assert.doesNotMatch(unknown, /\d+ pts/);
});

test('history load failures offer a retry and never fabricate points', () => {
  const text = render({ history: { isError: true, error: new Error('Network error') } });
  assert.match(text, /retry/i);
  assert.doesNotMatch(text, /\d+ pts|baseline mode/i);
});

test('loading a saved estimate does not prompt a new audit or display a score', () => {
  const text = render({ latest: { isLoading: true } });
  assert.doesNotMatch(text, /\/ 100|No career|Generate Career Analysis/i);
  assert.match(text, /Loading saved/i);
});

test('saved estimates identify the location and never combine stale metrics with the latest audit', () => {
  const text = render({
    latest: { data: { ...score, market_location: 'Kochi' } },
    metrics: { data: { previous_overall: 10, current_overall: 14, delta_7d: 4, snapshotted_at: '2026-03-04T02:00:00Z' } },
  });
  assert.match(text, /Kochi/);
  assert.doesNotMatch(text, /\+4 pts/);
  const all = render({ latest: { data: { ...score, market_location: '' } } });
  assert.match(all, /all locations/i);
});

test('a previous audit failure for another role is not displayed for the selected role', () => {
  const text = render({ refresh: {
    isError: true, variables: 'Unrelated role',
    error: { isAxiosError: true, response: { status: 422, data: { detail: 'A different role failed' } } },
  } });
  assert.doesNotMatch(text, /A different role failed/);
});

test('a completed action does not mark the same position done on a different audit or role', async (t) => {
  const { toggleWeeklyAction, clearCompletedWeeklyActions, setTargetRole, targetRole } = store.getState();
  t.after(() => {
    clearCompletedWeeklyActions();
    setTargetRole(targetRole);
  });
  toggleWeeklyAction(0, score.snapshotted_at);
  assert.match(render(), /1 \/ 1 Done/);
  const later = { ...score, snapshotted_at: '2026-03-13T03:00:00Z' };
  assert.match(render({ latest: { data: later } }), /0 \/ 1 Done/);
  setTargetRole('Different role');
  assert.match(render(), /0 \/ 1 Done/);
  toggleWeeklyAction(0, score.snapshotted_at);
  clearCompletedWeeklyActions('Different role');
  assert.match(render(), /0 \/ 1 Done/);
  setTargetRole(targetRole);
  assert.match(render(), /1 \/ 1 Done/);
  clearCompletedWeeklyActions();
  assert.match(render(), /0 \/ 1 Done/);
});
