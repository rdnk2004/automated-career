import { useState } from 'react';
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Activity } from 'lucide-react';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { useScoreHistory, useCareerMetrics } from '@/hooks/useAnalysis';
import { useSettingsStore } from '@/stores/settingsStore';

const ranges = [7, 30, 90, 365];

export function ScoreTrendChart({ savedAt }: { savedAt?: string }) {
  const [days, setDays] = useState(30);
  const { targetRole } = useSettingsStore();
  const history = useScoreHistory(targetRole, days);
  const metrics = useCareerMetrics(targetRole);
  const points = history.data?.snapshots.map((snapshot) => ({
    time: Date.parse(snapshot.snapshotted_at),
    LinkedIn: snapshot.linkedin_score,
    GitHub: snapshot.github_score,
    Resume: snapshot.resume_match_score,
    Overall: snapshot.overall_score,
  })) ?? [];

  // A refresh can complete before a separately cached metrics query catches up.
  const data = metrics.data;
  const delta = !metrics.isError && savedAt && data?.snapshotted_at === savedAt && data.previous_overall != null
    ? data.delta_7d
    : null;

  return (
    <Card className="min-w-0 glass-card border-border/40 shadow-xl overflow-hidden rounded-3xl">
      <CardHeader className="space-y-3 border-b border-border/30 bg-secondary/30">
        <CardTitle className="text-base font-bold font-heading flex items-center gap-2 text-foreground">
          <Activity className="h-4 w-4 text-indigo-400" />
          AI estimate history across locations
        </CardTitle>
        <div className="flex flex-wrap items-center gap-3 justify-between">
          <div className="flex gap-1 p-1 bg-secondary/50 rounded-xl border border-border/40 text-xs">
            {ranges.map((range) => (
              <button
                key={range}
                aria-pressed={days === range}
                onClick={() => setDays(range)}
                className={cn(
                  'px-2.5 py-1 rounded-lg font-semibold transition-all',
                  days === range ? 'bg-indigo-600 text-white' : 'text-muted-foreground hover:text-foreground'
                )}
              >
                {range}d
              </button>
            ))}
          </div>
          {delta != null && (
            <span className="text-xs font-semibold">
              {delta > 0 ? '+' : ''}{delta} pts over 7 days for the same location
            </span>
          )}
          {metrics.isError && (
            <button className="text-xs underline" onClick={() => metrics.refetch()}>Retry weekly change</button>
          )}
        </div>
      </CardHeader>
      <CardContent className="p-6">
        <div className="h-[260px] w-full flex flex-col items-center justify-center gap-3 text-muted-foreground text-sm text-center">
          {history.isLoading ? (
            <span role="status">Loading saved audits…</span>
          ) : history.isError ? (
            <>
              <p role="alert">Could not load audit history.</p>
              <Button variant="outline" onClick={() => history.refetch()}>Retry</Button>
            </>
          ) : points.length < 2 ? (
            <p>{points.length === 0
              ? 'No saved audits in this period. Choose a longer range.'
              : 'Run another audit to compare estimates over time.'}</p>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={points} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                <defs>
                  <linearGradient id="scoreAreaGradient" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#6366f1" stopOpacity={0.45} />
                    <stop offset="95%" stopColor="#6366f1" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" vertical={false} />
                <XAxis
                  dataKey="time" type="number" scale="time" domain={['dataMin', 'dataMax']}
                  tickFormatter={(time) => new Date(time).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}
                  fontSize={11} tickLine={false} minTickGap={24}
                />
                <YAxis domain={[0, 100]} fontSize={11} tickLine={false} ticks={[0, 25, 50, 75, 100]} />
                <Tooltip
                  content={({ active, payload }) => {
                    const point = payload?.[0]?.payload;
                    if (!active || !point) return null;
                    return (
                      <div className="p-3 rounded-2xl glass-panel border border-indigo-500/30 shadow-xl text-xs text-foreground text-left">
                        <time>{new Date(point.time).toLocaleString()}</time>
                        {['Overall', 'LinkedIn', 'GitHub', 'Resume'].map((key) => (
                          <div key={key} className="flex justify-between gap-3 mt-1"><span>{key}</span><strong>{point[key]}/100</strong></div>
                        ))}
                      </div>
                    );
                  }}
                />
                <Area type="linear" dataKey="Overall" stroke="#818cf8" strokeWidth={2.5} fill="url(#scoreAreaGradient)" dot />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
