import { create } from 'zustand';
import { persist } from 'zustand/middleware';

interface SettingsStore {
  targetRole: string;
  autoAudit: boolean;
  showEvidenceTags: boolean;
  preferredAtsFormat: 'standard' | 'modern' | 'minimal';
  weeklyProgress: Record<string, { savedAt: string; completed: number[] }>;

  // Actions
  setTargetRole: (role: string) => void;
  setAutoAudit: (enabled: boolean) => void;
  setShowEvidenceTags: (show: boolean) => void;
  setPreferredAtsFormat: (format: 'standard' | 'modern' | 'minimal') => void;
  toggleWeeklyAction: (index: number, savedAt: string) => void;
  clearCompletedWeeklyActions: (role?: string) => void;
}

export const useSettingsStore = create<SettingsStore>()(
  persist(
    (set) => ({
      targetRole: 'AI Engineer',
      autoAudit: false,
      showEvidenceTags: true,
      preferredAtsFormat: 'standard',
      weeklyProgress: {},

      setTargetRole: (targetRole) =>
        set({ targetRole: targetRole.trim() }),

      setAutoAudit: (autoAudit) =>
        set({ autoAudit }),

      setShowEvidenceTags: (showEvidenceTags) =>
        set({ showEvidenceTags }),

      setPreferredAtsFormat: (preferredAtsFormat) =>
        set({ preferredAtsFormat }),

      // Keep one checklist per role. A new audit can recommend different actions
      // at the same positions, so only restore the matching snapshot.
      toggleWeeklyAction: (index, savedAt) =>
        set(({ targetRole, weeklyProgress }) => {
          const previous = weeklyProgress[targetRole];
          const completed = previous?.savedAt === savedAt ? previous.completed : [];
          const next = completed.includes(index)
            ? completed.filter((i) => i !== index)
            : [...completed, index];
          return { weeklyProgress: { ...weeklyProgress, [targetRole]: { savedAt, completed: next } } };
        }),

      clearCompletedWeeklyActions: (role) =>
        set((state) => {
          if (role === undefined) return { weeklyProgress: {} };
          const weeklyProgress = { ...state.weeklyProgress };
          delete weeklyProgress[role];
          return { weeklyProgress };
        }),
    }),
    {
      name: 'career-os-settings-storage',
    }
  )
);
