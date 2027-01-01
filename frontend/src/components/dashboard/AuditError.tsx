import { isAxiosError } from 'axios';

export function AuditError({ error }: { error: unknown }) {
  if (isAxiosError(error)) {
    const status = error.response?.status;
    if (status === 422) {
      const detail = error.response?.data?.detail;
      if (typeof detail === 'string' && detail.trim()) return <>{detail}</>;
      return <>Check the role, import your profile, sync public repositories and save a resume and matching job results for this role.</>;
    }
    if (status === 401) return <>Check the API key used by this app and retry.</>;
    if (status === 429) return <>Too many audits. Wait a minute before trying again.</>;
    if (status && status >= 500) return <>Check the backend and AI service, then retry the audit.</>;
  }
  return <>Check your connection to Career OS and retry the audit.</>;
}
