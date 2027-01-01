import { api } from './api';
import { GithubRepo, RepoScan, RemediateResponse } from '../types/github';

interface TaskStatus {
  task_id: string;
  status: 'queued' | 'running' | 'completed' | 'failed';
  error?: string;
  result?: Record<string, unknown>;
}

async function waitForTask(taskId: string, timeoutMs: number) {
  if (typeof taskId !== 'string' || !taskId.trim()) throw new Error('Missing GitHub task ID.');
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 800));
    const { data } = await api.get<TaskStatus>(`/api/github/tasks/${encodeURIComponent(taskId)}`, {
      timeout: Math.max(1, deadline - Date.now()),
    });
    if (data?.task_id !== taskId) throw new Error('Unexpected GitHub task ID.');
    if (data.status === 'failed') throw new Error(data.error || 'GitHub task failed.');
    if (data.status === 'completed') return data.result;
    if (data.status !== 'running' && data.status !== 'queued') throw new Error('Unknown GitHub task status.');
  }
  throw new Error('Status check timed out. The GitHub task may still be running. Refresh to check.');
}

export const githubApi = {
  getRepos: async (health?: string): Promise<GithubRepo[]> => {
    const params = health ? { health } : {};
    const res = await api.get('/api/github/repos', { params });
    return res.data;
  },
  getLatestRepo: async (): Promise<GithubRepo | null> => {
    const res = await api.get('/api/github/latest');
    return res.data;
  },
  syncRepos: async () => {
    const { data } = await api.post<TaskStatus>('/api/github/sync', undefined, { timeout: 15000 });
    const result = await waitForTask(data?.task_id, 90000);
    const count = result?.synced_count;
    const coverage = result?.coverage;
    if (typeof count !== 'number' || !Number.isSafeInteger(count) || count < 0 ||
        (coverage !== 'public_only' && coverage !== 'public_and_collaborated')) {
      throw new Error('Cannot confirm repository count and coverage. Refresh to check.');
    }
    return { task_id: data.task_id, status: 'completed', result: { synced_count: count, coverage } };
  },
  evaluateRepo: async (repoFullName: string, targetRole?: string): Promise<{ portfolio_tier: string; resume_score: number }> => {
    const res = await api.post('/api/github/evaluate', {
      repo_full_name: repoFullName,
      target_role: targetRole,
    });
    return res.data;
  },
  scanRepo: async (repoFullName: string): Promise<RepoScan> => {
    const res = await api.post('/api/github/scan', { repo_full_name: repoFullName });
    return res.data;
  },
  scanAllRepos: async (): Promise<{ status: string; message: string }> => {
    const res = await api.post('/api/github/scan/all');
    return res.data;
  },
  scanBatchRepos: async (repoFullNames: string[]) => {
    const { data } = await api.post<TaskStatus>('/api/github/scan/batch', { repo_full_names: repoFullNames });
    const result = await waitForTask(data?.task_id, 60000);
    if (result?.scanned_count !== repoFullNames.length) {
      throw new Error('Could not confirm all requested scans. Refresh to check.');
    }
    return { task_id: data.task_id, status: 'completed', result };
  },
  generateReadme: async (repoFullName: string, style: string = 'recruiter'): Promise<{ readme_markdown: string; suggestion_id?: string }> => {
    const res = await api.post('/api/github/readme/generate', { repo_full_name: repoFullName, style });
    return res.data;
  },
  pushReadme: async (payload: { repoFullName: string; content: string }): Promise<{ committed: boolean; sha?: string }> => {
    const res = await api.post('/api/github/readme/push', { repo_full_name: payload.repoFullName, content: payload.content });
    return res.data;
  },
  remediateRepo: async (repoFullName: string, action: string): Promise<RemediateResponse> => {
    const res = await api.post('/api/github/remediate', { repo_full_name: repoFullName, action });
    return res.data;
  }
};
