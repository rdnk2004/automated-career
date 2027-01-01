import { useState, useEffect } from 'react';
import { isAxiosError } from 'axios';
import { useJobKeywords } from '@/hooks/useJobSearch';
import { JobSearchBar } from '@/components/resume/JobSearchBar';
import { JDKeywordCloud } from '@/components/resume/JDKeywordCloud';
import { GapHeatmap } from '@/components/resume/GapHeatmap';
import { ResumeVaultManager } from '@/components/resume/ResumeVaultManager';
import { ProjectRecommendations } from '@/components/resume/ProjectRecommendations';
import { ResumeDestroyerCard } from '@/components/resume/ResumeDestroyerCard';
import { useResumes, useCreateResume, useUpdateResume, useDeleteResume, useSetPrimaryResume, useAnalyzeWithDestroyer } from '@/hooks/useResumes';
import { useJobStore } from '@/stores/jobStore';
import { analysisApi } from '@/services/analysisApi';
import { toast } from '@/hooks/useToast';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { TargetedResume } from '@/types/resume';
import {
  FileText,
  Save,
} from 'lucide-react';

export default function Resume() {
  const { activeTitle, setActiveTitle, activeLocation } = useJobStore();
  const market = useJobKeywords(activeTitle, activeLocation);
  const { data: resumes = [] } = useResumes();
  const { mutateAsync: createResume } = useCreateResume();
  const { mutateAsync: updateResume, isPending: isUpdating } = useUpdateResume();
  const { mutateAsync: deleteResume } = useDeleteResume();
  const { mutateAsync: setPrimaryResume } = useSetPrimaryResume();
  const { mutateAsync: analyzeWithDestroyer, isPending: isAnalyzing } = useAnalyzeWithDestroyer();

  const [selectedResumeId, setSelectedResumeId] = useState<string | null>(null);
  const [editedText, setEditedText] = useState('');
  const [isExportingPdf, setIsExportingPdf] = useState(false);
  const [hasUnsavedChanges, setHasUnsavedChanges] = useState(false);

  // Auto-select primary or first resume matching activeTitle or first available
  useEffect(() => {
    if (resumes.length > 0) {
      if (!selectedResumeId || !resumes.some((r) => r.id === selectedResumeId)) {
        const matchingRole = resumes.find(
          (r) => r.target_role.toLowerCase() === (activeTitle || '').toLowerCase() && r.is_primary
        ) || resumes.find(
          (r) => r.target_role.toLowerCase() === (activeTitle || '').toLowerCase()
        ) || resumes[0];

        setSelectedResumeId(matchingRole.id);
        setEditedText(matchingRole.raw_text);
        setHasUnsavedChanges(false);
      }
    }
  }, [resumes, activeTitle, selectedResumeId]);

  const activeResume = resumes.find((r) => r.id === selectedResumeId) || null;

  const review = !hasUnsavedChanges &&
    activeResume?.last_analysis?.market_location === activeLocation.trim().toLowerCase()
    ? activeResume?.last_analysis : undefined;

  const handleSelectResume = (resume: TargetedResume) => {
    if (isUpdating || isAnalyzing) return;
    if (hasUnsavedChanges && !window.confirm('Discard unsaved changes to this resume?')) return;
    setSelectedResumeId(resume.id);
    setEditedText(resume.raw_text);
    setHasUnsavedChanges(false);
    if (resume.target_role && resume.target_role !== activeTitle) {
      setActiveTitle(resume.target_role);
    }
  };

  const handleTextChange = (val: string) => {
    setEditedText(val);
    setHasUnsavedChanges(true);
  };

  const handleSaveText = async () => {
    if (!activeResume || isUpdating) return false;
    try {
      await updateResume({ id: activeResume.id, payload: { raw_text: editedText } });
      setHasUnsavedChanges(false);
      toast.success('Resume saved');
      return true;
    } catch {
      toast.error('Save failed', 'Your edits are still in the editor. Retry before reviewing.');
      return false;
    }
  };

  const handleInsertBullets = (bullets: string[]) => {
    const formatted = `\n\n• ${bullets.join('\n• ')}`;
    const newText = editedText + formatted;
    setEditedText(newText);
    setHasUnsavedChanges(true);
  };

  const handleRunDestroyer = async () => {
    if (!activeResume || isUpdating || isAnalyzing) return;
    if (activeTitle.trim().toLowerCase() !== activeResume.target_role.trim().toLowerCase()) {
      toast.error('Role mismatch', 'Select a resume for this search or search for the resume’s target role.');
      return;
    }
    if (!market.data?.length) {
      toast.error('Job evidence unavailable', market.isLoading
        ? 'Wait for the search to finish.' : 'Run a search with matching job descriptions first.');
      return;
    }
    if (hasUnsavedChanges && !(await handleSaveText())) return;
    try {
      const audit = await analyzeWithDestroyer({ id: activeResume.id, location: activeLocation });
      toast.success('Resume review saved', 'AI fit estimate ' + audit.match_score + '/100');
    } catch (error) {
      const detail = isAxiosError(error) && error.response?.data?.detail;
      toast.error('Review unavailable', typeof detail === 'string' ? detail : 'No new score was saved.');
    }
  };

  const handleExportPdf = async () => {
    if (!activeResume) return;
    setIsExportingPdf(true);
    try {
      await analysisApi.exportResumePdf(editedText, activeResume.target_role);
      toast.success('Resume PDF downloaded');
    } catch (error) {
      toast.error('PDF generation failed', error instanceof Error ? error.message : 'Retry export');
    } finally {
      setIsExportingPdf(false);
    }
  };

  const wordCount = editedText.trim() ? editedText.trim().split(/\s+/).length : 0;

  return (
    <div className="flex flex-col h-full overflow-hidden animate-fade-in">
      <JobSearchBar />

      {/* Main Workspace Container */}
      <div className="flex-1 overflow-y-auto p-4 sm:p-6 lg:p-8 space-y-6">
        {/* Multi-Resume Role Vault Manager Bar */}
        <ResumeVaultManager
          resumes={resumes}
          selectedResumeId={selectedResumeId}
          onSelectResume={handleSelectResume}
          onCreateResume={(payload) => createResume(payload)}
          onDeleteResume={(id) => deleteResume(id)}
          onSetPrimary={(id) => setPrimaryResume(id)}
          onExportPdf={handleExportPdf}
          isExporting={isExportingPdf}
          activeRole={activeTitle || 'AI Engineer'}
          onSelectRole={(role) => setActiveTitle(role)}
        />

        {/* Dual-Column Interactive Studio (Active when >= 1 resume in vault) */}
        {activeResume ? (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
            {/* Left Column (5 Cols): Active Resume Editor, Project Recommendations, JD Heatmap */}
            <div className="lg:col-span-5 space-y-6">
              {/* Live Resume Editor Card */}
              <Card className="glass-card border-border/40 shadow-xl rounded-2xl overflow-hidden">
                <CardHeader className="pb-3 border-b border-border/30 bg-secondary/30">
                  <div className="flex items-center justify-between">
                    <CardTitle className="text-sm font-bold font-heading text-foreground flex items-center gap-2">
                      <div className="p-1.5 rounded-xl bg-indigo-500/10 text-indigo-400 border border-indigo-500/20 shadow-sm">
                        <FileText className="h-4 w-4" />
                      </div>
                      {activeResume?.title || 'Resume Content'}
                    </CardTitle>

                    <div className="flex items-center gap-2">
                      {hasUnsavedChanges && (
                        <Badge variant="outline" className="text-[10px] bg-amber-500/15 text-amber-300 border-amber-500/30">
                          Unsaved Edits
                        </Badge>
                      )}
                      <Button
                        size="xs"
                        onClick={handleSaveText}
                        disabled={!hasUnsavedChanges || isUpdating}
                        className="h-7 text-xs bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg font-semibold gap-1"
                      >
                        <Save className="h-3 w-3" />
                        {isUpdating ? 'Saving...' : 'Save'}
                      </Button>
                    </div>
                  </div>
                </CardHeader>

                <CardContent className="p-4 space-y-3">
                  <textarea
                    rows={14}
                    disabled={isUpdating || isAnalyzing}
                    aria-label="Resume text"
                    value={editedText}
                    onChange={(e) => handleTextChange(e.target.value)}
                    placeholder="Paste or edit your resume text here..."
                    className="w-full p-3.5 text-xs font-mono rounded-xl border border-border/40 bg-slate-950/80 text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-indigo-500 resize-none shadow-inner leading-relaxed"
                  />

                  <div className="flex items-center justify-between text-[11px] text-muted-foreground font-mono">
                    <span>
                      {wordCount} words • {editedText.length} chars
                    </span>
                    <span className="text-indigo-300">
                      Target: {activeResume?.target_role || activeTitle}
                    </span>
                  </div>
                </CardContent>
              </Card>

              {/* Featured GitHub Project Recommendations */}
              <ProjectRecommendations
                projects={review?.recommended_projects}
                targetRole={activeResume?.target_role || activeTitle}
                onInsertBullets={handleInsertBullets}
              />

              {/* Live Job Description Keyword Cloud & Skill Heatmap */}
              <JDKeywordCloud />
              <GapHeatmap />
            </div>

            {/* Right Column (7 Cols): The Resume Destroyer Teardown & Reconstruction */}
            <div className="lg:col-span-7 space-y-6">
              {review?.checked_at && (
                <p className="text-xs text-muted-foreground mb-3">
                  Saved review · {review.market_location || 'All locations'} · Job search from{' '}
                  {new Date(review.checked_at).toLocaleString()}
                </p>
              )}
              <ResumeDestroyerCard
                audit={review}
                isLoading={isAnalyzing || isUpdating}
                onAnalyze={handleRunDestroyer}
                targetRole={activeResume?.target_role || activeTitle}
              />
            </div>
          </div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <JDKeywordCloud />
            <GapHeatmap />
          </div>
        )}
      </div>
    </div>
  );
}
