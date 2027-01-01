import { api } from './api';
import {
  CareerScore,
  SuggestionSet,
  ResumeSuggestion,
  CareerScoreHistory,
  CareerMetrics,
} from '../types/analysis';

export const analysisApi = {
  latest: async (targetRole: string): Promise<CareerScore | null> => {
    const res = await api.get('/api/analysis/latest', { params: { target_role: targetRole } });
    return res.data;
  },
  synthesize: async (targetRole: string, location?: string): Promise<CareerScore> => {
    const res = await api.post('/api/analysis/synthesis', { target_role: targetRole, location });
    return res.data;
  },
  analyzeLinkedIn: async (targetRole: string, location?: string): Promise<SuggestionSet> => {
    const res = await api.post('/api/analysis/linkedin', { target_role: targetRole, location });
    return res.data;
  },
  analyzeResume: async (resumeText: string, targetRole: string, location?: string): Promise<ResumeSuggestion> => {
    const res = await api.post('/api/analysis/resume', { resume_text: resumeText, target_role: targetRole, location });
    return res.data;
  },
  getHistory: async (targetRole?: string, days: number = 30): Promise<CareerScoreHistory> => {
    const res = await api.get('/api/analysis/history', {
      params: { target_role: targetRole, days },
    });
    return res.data;
  },
  getMetrics: async (targetRole?: string): Promise<CareerMetrics> => {
    const res = await api.get('/api/analysis/metrics', {
      params: { target_role: targetRole },
    });
    return res.data;
  },
  exportResumePdf: async (text: string, targetRole: string): Promise<void> => {
    if (!text.trim()) throw new Error('Add resume content before exporting.');
    const payload = { raw_text: text, target_role: targetRole };
    const res = await api.post('/api/analysis/resume/export-pdf', payload, {
      responseType: 'blob',
    });
    const blob = new Blob([res.data], { type: 'application/pdf' });
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'Resume.pdf';
    document.body.appendChild(a);
    a.click();
    window.URL.revokeObjectURL(url);
    document.body.removeChild(a);
  },
};
