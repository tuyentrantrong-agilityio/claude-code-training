import type { DocumentItem, DocumentStatus } from './api';

export const STATUS_LABEL: Record<DocumentStatus, string> = {
  processing: 'Processing',
  ready: 'Ready',
  failed: 'Failed',
};

export const STATUS_PILL: Record<DocumentStatus, string> = {
  processing: 'bg-warn-bg text-warn',
  ready: 'bg-sunken text-muted',
  failed: 'bg-bad-bg text-bad',
};

export const VISIBILITY_LABEL = {
  private: 'Only me',
  org: 'Whole organization',
} as const;

export function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString();
}

/** One line under the title: file name, who owns it and when it was added. */
export function documentMeta(doc: DocumentItem, size: string): string {
  const owner = doc.is_owner ? 'You' : (doc.owner_name ?? 'Someone');
  return [doc.filename, size, owner, formatDate(doc.created_at)].filter(Boolean).join(' / ');
}
