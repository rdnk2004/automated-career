import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useJobStore } from '@/stores/jobStore';
import { analysisApi } from '@/services/analysisApi';
import { CareerScore, CareerScoreHistory, CareerMetrics } from '@/types/analysis';

// If this session has no search for the role, the server selects the last saved market.
function selectedLocation(role: string) {
  const { locationsByRole } = useJobStore.getState();
  const key = role.trim().toLowerCase();
  return Object.prototype.hasOwnProperty.call(locationsByRole, key) ? locationsByRole[key] : undefined;
}

/**
 * Fetches the latest cached career score. Uses a query but does NOT
 * auto-trigger synthesis (which would burn Gemini credits).
 * Call refreshCareerScore() to trigger a fresh synthesis.
 */
export const useCareerScore = (targetRole: string) => {
  return useQuery<CareerScore | null>({
    queryKey: ['career-score', targetRole],
    queryFn: () => analysisApi.latest(targetRole),
    staleTime: 60_000,
    enabled: !!targetRole,
  });
};

/**
 * Fetch historical career score snapshots for trend visualization.
 */
export const useScoreHistory = (targetRole?: string, days: number = 30) => {
  return useQuery<CareerScoreHistory>({
    queryKey: ['score-history', targetRole, days],
    queryFn: () => analysisApi.getHistory(targetRole, days),
  });
};

/**
 * Fetch comparable seven-day changes and the highest-scoring dimension.
 */
export const useCareerMetrics = (targetRole?: string) => {
  return useQuery<CareerMetrics>({
    queryKey: ['career-metrics', targetRole],
    queryFn: () => analysisApi.getMetrics(targetRole),
  });
};

/**
 * Manually trigger career score synthesis.
 * Updates the cache so useCareerScore consumers get the new data.
 */
export const useRefreshCareerScore = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (targetRole: string) => analysisApi.synthesize(targetRole, selectedLocation(targetRole)),
    onSuccess: (data, targetRole) => {
      queryClient.setQueryData(['career-score', targetRole], data);
      queryClient.invalidateQueries({ queryKey: ['score-history'] });
      queryClient.invalidateQueries({ queryKey: ['career-metrics'] });
    },
  });
};

/**
 * Trigger LinkedIn profile analysis.
 */
export const useLinkedInAnalysis = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (targetRole: string) => analysisApi.analyzeLinkedIn(targetRole, selectedLocation(targetRole)),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['career-score'] });
      queryClient.invalidateQueries({ queryKey: ['score-history'] });
      queryClient.invalidateQueries({ queryKey: ['career-metrics'] });
    },
  });
};
