import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight, FileText, Github, Linkedin, RefreshCw, Sparkles, Target } from 'lucide-react';
import { useCareerScore, useRefreshCareerScore } from '@/hooks/useAnalysis';
import { useSettingsStore } from '@/stores/settingsStore';
import { toast } from '@/hooks/useToast';
import { ActionsList } from '@/components/dashboard/ActionsList';
import { AuditError } from '@/components/dashboard/AuditError';
import { CareerScoreCard } from '@/components/dashboard/CareerScoreCard';
import { ScoreTrendChart } from '@/components/dashboard/ScoreTrendChart';
import { MetricCardSkeleton } from '@/components/ui/skeleton';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';

const workspaces = [
  { href: '/linkedin', icon: Linkedin, title: 'LinkedIn Studio', description: 'Import your profile and review changes', color: 'text-blue-400' },
  { href: '/github', icon: Github, title: 'GitHub Portfolio', description: 'Sync your public repositories', color: 'text-purple-400' },
  { href: '/resume', icon: FileText, title: 'Resume Matcher', description: 'Save a resume and search job boards', color: 'text-emerald-400' },
];

export default function Dashboard() {
  const { targetRole, setTargetRole } = useSettingsStore();
  const [roleInput, setRoleInput] = useState(targetRole);
  const latest = useCareerScore(targetRole);
  const refresh = useRefreshCareerScore();
  const score = latest.data;
  const canRun = !!roleInput.trim() && !refresh.isPending;

  // The command palette can switch roles while the dashboard is open.
  useEffect(() => setRoleInput(targetRole), [targetRole]);

  const handleAudit = () => {
    if (!canRun) return;
    const role = roleInput.trim();
    setTargetRole(role);
    refresh.mutate(role, {
      onSuccess: () => toast.success('Audit saved', role),
      onError: (error) => toast.error('Audit failed', <AuditError error={error} />),
    });
  };

  return (
    <div className="p-4 sm:p-8 space-y-8 animate-fade-in max-w-7xl mx-auto">
      <div className="relative p-6 sm:p-8 rounded-3xl bg-gradient-to-r from-indigo-950/80 via-slate-900/90 to-purple-950/80 border border-indigo-500/20 shadow-2xl overflow-hidden backdrop-blur-xl">
        <div className="absolute -top-24 -right-24 w-96 h-96 bg-indigo-500/10 rounded-full blur-3xl pointer-events-none" />
        <div className="relative flex flex-col lg:flex-row lg:items-center justify-between gap-6">
          <div className="space-y-2">
            <h1 className="text-2xl sm:text-3xl font-extrabold font-heading tracking-tight text-white">
              Welcome back, <span className="gradient-text">RDNK</span>
            </h1>
            <p className="text-xs sm:text-sm text-slate-300 max-w-xl leading-relaxed">
              Compare your LinkedIn profile, public repositories and resume with matching job descriptions from a saved search.
            </p>
          </div>
          <form
            onSubmit={(event) => { event.preventDefault(); handleAudit(); }}
            className="flex flex-col sm:flex-row items-stretch sm:items-center gap-3 p-2.5 rounded-2xl bg-slate-900/85 border border-white/10 shadow-lg"
          >
            <div className="flex items-center gap-2 px-3 py-2 bg-secondary/40 rounded-xl border border-border/40">
              <Target className="h-4 w-4 text-indigo-400 shrink-0" />
              <Input
                aria-label="Target role for audit"
                value={roleInput}
                maxLength={200}
                onChange={(e) => setRoleInput(e.target.value)}
                placeholder="e.g. AI Engineer"
                className="h-7 w-full sm:w-44 bg-transparent border-0 p-0 text-xs font-medium focus-visible:ring-0 text-foreground"
              />
            </div>
            <Button type="submit" disabled={!canRun} className="bg-indigo-600 hover:bg-indigo-500 text-white rounded-xl px-5 h-10 text-xs font-semibold gap-2">
              <RefreshCw className={refresh.isPending ? 'h-3.5 w-3.5 animate-spin' : 'h-3.5 w-3.5'} />
              {refresh.isPending ? 'Running audit…' : 'Run Audit'}
            </Button>
          </form>
        </div>
      </div>

      {refresh.isError && refresh.variables === targetRole && (
        <p role="alert" className="rounded-xl border border-red-400/30 p-4 text-sm text-red-200">
          Audit failed. <AuditError error={refresh.error} />
        </p>
      )}
      {latest.isError && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-red-400/30 p-4 text-sm text-red-200">
          <span>Could not load the latest audit. {score && 'Showing the previously loaded result.'}</span>
          <Button variant="outline" onClick={() => latest.refetch()}>Retry</Button>
        </div>
      )}

      {score ? (
        <section className="space-y-5">
          <div className="space-y-1 break-words">
            <h2 className="font-bold text-lg">Saved audit for {targetRole}</h2>
            <p className="text-sm text-muted-foreground">
              {score.resume_title && <span>{score.resume_title} · </span>}
              {score.market_location != null && <span>{score.market_location || 'All locations'} · </span>}
              {score.snapshotted_at && <time dateTime={score.snapshotted_at}>{new Date(score.snapshotted_at).toLocaleString()}</time>}
            </p>
          </div>
          <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-4">
            {(['linkedin', 'github', 'resume', 'overall'] as const).map((dimension) => (
              <CareerScoreCard key={dimension} dimension={dimension} score={score[dimension]} />
            ))}
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <ScoreTrendChart savedAt={score.snapshotted_at} />
            <ActionsList actions={score.weekly_actions} savedAt={score.snapshotted_at} />
          </div>
        </section>
      ) : latest.isLoading || refresh.isPending ? (
        <div role="status" className="grid gap-6 md:grid-cols-2 lg:grid-cols-4">
          <span className="sr-only">{refresh.isPending ? 'Running audit…' : 'Loading saved audit…'}</span>
          {Array.from({ length: 4 }, (_, i) => <MetricCardSkeleton key={i} />)}
        </div>
      ) : !latest.isError && (
        <div className="glass-card rounded-3xl p-8 sm:p-12 text-center border border-dashed border-border/60 space-y-3">
          <Sparkles className="h-7 w-7 text-indigo-400 mx-auto" />
          <h2 className="text-xl font-bold font-heading">No saved audit for {targetRole}</h2>
          <p className="text-sm text-muted-foreground max-w-lg mx-auto leading-relaxed">
            Import your LinkedIn profile and sync your public repositories. Save a resume for this role and mark it primary if you have several.
            Search for matching jobs, then run an audit.
          </p>
        </div>
      )}

      <nav aria-label="Career workspaces" className="grid gap-4 md:grid-cols-3">
        {workspaces.map(({ href, title, description, color, icon: Icon }) => (
          <Link key={href} to={href} className="p-5 rounded-2xl glass-card glass-card-hover border border-border/40 flex items-center gap-3 group">
            <Icon className={'h-5 w-5 shrink-0 ' + color} />
            <div>
              <h3 className="text-sm font-bold font-heading group-hover:text-indigo-300">{title}</h3>
              <p className="text-xs text-muted-foreground mt-0.5">{description}</p>
            </div>
            <ArrowUpRight className="ml-auto h-4 w-4 shrink-0 text-muted-foreground group-hover:text-indigo-400" />
          </Link>
        ))}
      </nav>
    </div>
  );
}
