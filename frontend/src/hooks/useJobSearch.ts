import { useEffect } from 'react';
import { useQuery, useMutation } from '@tanstack/react-query';
import { useJobStore } from '@/stores/jobStore';
import { jobsApi } from '@/services/jobsApi';
import { analysisApi } from '@/services/analysisApi';

const searchOptions = (title: string, location: string, limit = 30) => ({
  queryKey: ['jobs', title, location, limit],
  queryFn: () => jobsApi.searchJobs(title, location, limit),
  retry: false,
  refetchOnWindowFocus: false,
});

export const useJobSearch = (title: string, location: string, limit = 30) => {
  // A cached search can become active again without running its query function.
  const rememberSearch = useJobStore(state => state.rememberSearch);
  useEffect(() => {
    if (title.trim()) rememberSearch(title, location);
  }, [title, location, rememberSearch]);

  return useQuery({ ...searchOptions(title, location, limit), enabled: !!title.trim() });
};

export const useJobKeywords = (title: string, location: string) => {
  // Observe the same search result. Independent keyword requests could race ingestion.
  const query = useQuery({ ...searchOptions(title, location), enabled: false });
  return {
    data: query.isSuccess && !query.isFetching ? query.data.keywords : undefined,
    isLoading: query.isFetching,
    isError: query.isError,
  };
};

export const useResumeSuggestion = () => {
  return useMutation({
    mutationFn: ({ resumeText, targetRole }: { resumeText: string, targetRole: string }) => 
      analysisApi.analyzeResume(resumeText, targetRole, useJobStore.getState().activeLocation)
  });
};
