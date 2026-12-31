export interface JobListing { id: string; indeed_id: string; title: string; company?: string | null; source_url?: string | null; location?: string | null; description: string; salary_range?: string | null; job_type?: string | null; target_role: string; fetched_at: string; }
export interface JDKeyword { id: string; target_role: string; keyword: string; frequency: number; is_technical: boolean; last_seen_at: string; }

export interface JobSearchResult {
  jobs: JobListing[];
  keywords: JDKeyword[];
  checked_boards: string[];
  failed_boards: string[];
  truncated: boolean;
  checked_at: string;
}
