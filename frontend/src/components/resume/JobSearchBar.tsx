import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { useJobStore } from '@/stores/jobStore';
import { useJobSearch } from '@/hooks/useJobSearch';
import {
  Search,
  Sparkles,
  Briefcase,
  MapPin,
} from 'lucide-react';

export function JobSearchBar() {
  const {
    activeTitle,
    setActiveTitle,
    activeLocation,
    setActiveLocation,
  } = useJobStore();

  const [titleInput, setTitleInput] = useState(activeTitle);
  const [locationInput, setLocationInput] = useState(activeLocation);
  const { isFetching, isError, data, refetch } = useJobSearch(activeTitle, activeLocation);

  useEffect(() => { setTitleInput(activeTitle); }, [activeTitle]);

  const quickRoles = [
    'AI Engineer',
    'Senior Frontend Engineer',
    'Full Stack Engineer',
    'MLOps Architect',
    'Staff Software Engineer',
  ];

  const handleSearch = (roleOverride?: string) => {
    const title = (roleOverride || titleInput).trim();
    const location = locationInput.trim();
    if (!title || isFetching) return;
    setTitleInput(title);
    setLocationInput(location);
    if (title === activeTitle && location === activeLocation) {
      void refetch();
      return;
    }
    setActiveTitle(title);
    setActiveLocation(location);
  };

  return (
    <div className="max-h-[55vh] overflow-y-auto shrink-0 p-4 sm:p-6 bg-card/60 backdrop-blur-xl border-b border-border/40 space-y-4">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="space-y-1">
          <h2 className="text-2xl font-extrabold font-heading tracking-tight text-foreground flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 shadow-sm">
              <Briefcase className="h-5 w-5" />
            </div>
            Resume Market Matcher
          </h2>
          <p className="text-xs text-muted-foreground">
            Search configured company boards and compare the skills in matching postings.
          </p>
        </div>

        {/* Dual Input Search Bar (Title & Location) */}
        <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5">
          <div className="relative flex-1 sm:w-64">
            <Search className="h-3.5 w-3.5 absolute left-3.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={titleInput}
              onChange={(e) => setTitleInput(e.target.value)}
              aria-label="Target role"
              placeholder="Target Role (e.g. AI Engineer)"
              className="pl-9 h-10 text-xs rounded-xl bg-slate-950/80 border-border/50"
              onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
            />
          </div>

          <div className="relative w-full sm:w-40">
            <MapPin className="h-3.5 w-3.5 absolute left-3.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={locationInput}
              onChange={(e) => setLocationInput(e.target.value)}
              aria-label="Location"
              placeholder="All locations"
              className="pl-9 h-10 text-xs rounded-xl bg-slate-950/80 border-border/50"
              onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
            />
          </div>

          <Button
            onClick={() => handleSearch()}
            disabled={isFetching || !titleInput.trim()}
            className="bg-indigo-600 hover:bg-indigo-500 text-white shadow-lg shadow-indigo-600/30 rounded-xl h-10 px-5 text-xs font-semibold gap-1.5 shrink-0"
          >
            <Sparkles className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} />
            {isFetching ? 'Checking…' : 'Search jobs'}
          </Button>
        </div>
      </div>

      {/* Quick Roles & Live Telemetry Pill */}
      <div className="flex flex-wrap items-center justify-between gap-3 pt-1 border-t border-border/30">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-muted-foreground font-semibold uppercase tracking-wider">
            Quick Roles:
          </span>
          <div className="flex flex-wrap gap-1.5">
            {quickRoles.map((role) => (
              <button type="button"
                key={role}
                disabled={isFetching}
                onClick={() => handleSearch(role)}
                className="rounded-md border px-2 cursor-pointer bg-secondary/40 hover:bg-indigo-500/15 hover:text-indigo-300 hover:border-indigo-500/30 transition-all text-[11px] py-0.5"
              >
                {role}
              </button>
            ))}
          </div>
        </div>

      </div>
      <div aria-live="polite" className="text-xs text-muted-foreground space-y-2">
        {isFetching ? <p>Checking company boards…</p> : isError ? (
          <p role="alert" className="text-rose-300">
            Search unavailable. Check the connection and board configuration, then try again.
          </p>
        ) : data && (
          <>
            <p>
              {data.jobs.length ? `${data.jobs.length}${data.truncated ? '+' : ''} matching jobs` : 'No matching jobs'}
              {' for '}{activeTitle} · {activeLocation || 'All locations'} · Checked {data.checked_boards.join(', ')}
              {' on '}{new Date(data.checked_at).toLocaleString()}
            </p>
            {!!data.failed_boards.length && (
              <p className="text-amber-300">Partial coverage. Could not check {data.failed_boards.join(', ')}.</p>
            )}
            {data.truncated && <p>Keywords cover only the first {data.jobs.length} matches.</p>}
            {!!data.jobs.length && (
              <details>
                <summary className="cursor-pointer text-indigo-300">View postings</summary>
                <ul className="space-y-1.5 mt-2">
                  {data.jobs.map(job => (
                    <li key={job.id}>
                      {job.source_url ? (
                        <a href={job.source_url} target="_blank" rel="noopener noreferrer" className="underline text-indigo-200">
                          {job.title}
                        </a>
                      ) : job.title}
                      {' · '}{job.company} · {job.location || 'Location unavailable'}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </>
        )}
      </div>
    </div>
  );
}
