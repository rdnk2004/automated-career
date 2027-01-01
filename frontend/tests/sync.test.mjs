import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createServer } from 'vite'

let vite, api, githubApi
const load = path => vite.ssrLoadModule('/src/' + path)
before(async () => {
  vite = await createServer({
    configFile: false,
    envFile: false,
    resolve: { alias: { '@': fileURLToPath(new URL('../src', import.meta.url)) } },
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
    esbuild: { jsx: 'automatic' },
  })
  api = (await load('services/api.ts')).api
  githubApi = (await load('services/githubApi.ts')).githubApi
})
after(async () => { await vite?.close() })

function taskResponses(t, responses) {
  let now = Date.now()
  t.mock.method(Date, 'now', () => now)
  t.mock.method(globalThis, 'setTimeout', (fn, delay) => {
    now += delay
    queueMicrotask(fn)
  })
  api.defaults.adapter = async config => {
    const data = responses.length > 1 ? responses.shift() : responses[0]
    if (data instanceof Error) throw data
    return { data, config, status: 200, headers: {} }
  }
}

const queued = { task_id: 'one', status: 'queued' }
const running = { ...queued, status: 'running' }
const failed = { ...queued, status: 'failed', error: 'Repository listing interrupted' }
const result = { synced_count: 2, coverage: 'public_only' }

test('sync waits for terminal status and reports limited coverage', async t => {
  taskResponses(t, [queued, running, { ...queued, status: 'completed', result }])
  assert.deepEqual((await githubApi.syncRepos()).result, result)
})

test('a failed sync propagates the actual task error', async t => {
  taskResponses(t, [queued, failed])
  await assert.rejects(githubApi.syncRepos(), /Repository listing interrupted/)
})

test('an expired sync poll is not a successful sync', async t => {
  taskResponses(t, [queued, running])
  await assert.rejects(githubApi.syncRepos(), /timed out|still running/i)
})

test('missing task identifiers and unreadable results cannot confirm success', async t => {
  taskResponses(t, [{ status: 'queued' }, queued, { ...queued, status: 'completed' }])
  await assert.rejects(githubApi.syncRepos())
  await assert.rejects(githubApi.syncRepos())
})

test('completed tasks must belong to the requested sync and carry a valid count and scope', async t => {
  taskResponses(t, [
    queued, { task_id: 'another', status: 'completed', result },
    queued, { ...queued, status: 'completed', result: { ...result, synced_count: -1 } },
    queued, { ...queued, status: 'completed', result: { synced_count: 3 } },
    queued, { ...queued, status: 'completed', result: { synced_count: 0, coverage: 'public_and_collaborated' } },
  ])
  await assert.rejects(githubApi.syncRepos())
  await assert.rejects(githubApi.syncRepos())
  await assert.rejects(githubApi.syncRepos())
  assert.equal((await githubApi.syncRepos()).result.synced_count, 0)
})

test('batch scan failures surface without dropping the original error', async t => {
  taskResponses(t, [queued, failed])
  await assert.rejects(githubApi.scanBatchRepos(['sample/repo']), /Repository listing interrupted/)
})

function render(Component, props, profile) {
  const client = new QueryClient()
  if (profile) client.setQueryData(['profile'], profile)
  return renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(Component, props)))
}

const profile = { sections: [
  { id: 'h', section_type: 'headline', content: { headline: 'Student', location: 'Kochi' } },
  { id: 'a', section_type: 'about', content: { summary: 'My story' }, ai_score: 0 },
] }

test('LinkedIn omits unmeasured scores and renders a measured zero', async () => {
  const { default: LinkedIn } = await load('pages/LinkedIn.tsx')
  const html = render(LinkedIn, {}, profile)
  assert.doesNotMatch(html, /Strength:|78\/100/)
  assert.match(html, />0\/100</)
})

test('a missing location stays blank in the LinkedIn preview', async () => {
  const { HeadlineEditor } = await load('components/linkedin/editors/HeadlineEditor.tsx')
  const html = render(HeadlineEditor, { content: { headline: 'Analyst' }, isEditing: false })
  assert.doesNotMatch(html, /San Francisco|Open to Remote/)
})

test('the profile editor distinguishes a failed read from a missing import', async () => {
  const { ProfileEditor } = await load('components/linkedin/ProfileEditor.tsx')
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
  await assert.rejects(client.fetchQuery({ queryKey: ['profile'], queryFn: () => { throw new Error('Offline') } }))
  const html = renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(ProfileEditor)))
  assert.match(html, /retry/i)
  assert.doesNotMatch(html, /No LinkedIn Profile Data Imported/i)
})

test('staged headline and About text survive entering edit mode without losing local edits', async t => {
  const { Button } = await load('components/ui/button.tsx')
  const { useProfileStore } = await load('stores/profileStore.ts')
  const { LinkedInCategorizedStudio } = await load('components/linkedin/LinkedInCategorizedStudio.tsx')
  const { ProfileEditor } = await load('components/linkedin/ProfileEditor.tsx')
  const suggestions = {
    headline_alternatives: [{ headline: 'Data analyst' }],
    about_rewrite: 'I investigate messy datasets.',
  }
  // Capture actual controls during the render without installing a DOM emulator.
  const buttons = []
  const renderButton = Button.render
  t.mock.method(Button, 'render', (props, ref) => {
    if (props.onClick) buttons.push(props)
    return renderButton(props, ref)
  })
  t.mock.method(globalThis, 'setTimeout', () => 0)
  useProfileStore.getState().setDraftContent('h', { headline: 'Student', location: 'Remote' })
  t.after(() => useProfileStore.getState().clearAllDrafts())
  render(LinkedInCategorizedStudio, { profile, suggestions })
  render(ProfileEditor, {}, profile)
  const click = label => {
    const matches = buttons.filter(b => [b.children].flat().includes(label))
    assert.ok(matches.length, 'Missing control ' + label)
    for (const button of matches) button.onClick()
  }
  click('Stage to Headline')
  click('Stage to About')
  click('Edit All')
  const { draftEdits } = useProfileStore.getState()
  assert.deepEqual(draftEdits.h, { headline: 'Data analyst', location: 'Remote' })
  assert.equal(draftEdits.a.summary, suggestions.about_rewrite)
  assert.equal(draftEdits.a.text, suggestions.about_rewrite)
  assert.equal(profile.sections[0].content.headline, 'Student')
})

test('unassessed GitHub repositories do not claim technologies or a license', async () => {
  const { ProjectIntelligencePanel } = await load('components/github/ProjectIntelligencePanel.tsx')
  const { LatestRepoSpotlight } = await load('components/github/LatestRepoSpotlight.tsx')
  const panel = render(ProjectIntelligencePanel, { repoFullName: 'sample/demo' })
  const spotlight = render(LatestRepoSpotlight, { repo: { name: 'demo', full_name: 'sample/demo' } })
  assert.doesNotMatch(panel, /FastAPI|Production-Ready|Architected|>75</)
  assert.doesNotMatch(spotlight, />MIT</)
  const incomplete = render(ProjectIntelligencePanel, { repoFullName: 'sample/demo', scan: { resume_score: 0 } })
  assert.match(incomplete, />0</)
  assert.doesNotMatch(incomplete, /FastAPI|Architected|Production-Grade|Dockerized|CI\/CD Active|Tests Present|Copy All Bullets/)

})
