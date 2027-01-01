import { api } from './api';
import type { JobSearchResult } from '../types/jobs';

export const jobsApi = {
  searchJobs: async (title: string, location: string, limit = 30): Promise<JobSearchResult> => {
    const res = await api.get<JobSearchResult>('/api/jobs/search', {
      params: { title, location, limit, include_details: true },
    });
    return res.data;
  },
};
