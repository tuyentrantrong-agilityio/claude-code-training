import { api, apiErrorFrom, getCsrfToken } from '../../lib/api';

export type DocumentStatus = 'processing' | 'ready' | 'failed';
export type Visibility = 'private' | 'org';
export type Scope = 'all' | 'mine' | 'shared';

export interface DocumentItem {
  id: string;
  title: string;
  filename: string;
  mime_type: string | null;
  size_bytes: number;
  visibility: Visibility;
  status: DocumentStatus;
  error: string | null;
  owner_id: string;
  owner_name: string | null;
  is_owner: boolean;
  locator_kind: 'page' | 'section';
  created_at: string;
  updated_at: string;
}

export interface DocumentDetail extends DocumentItem {
  chunk_count: number;
  preview: string | null;
}

export type StatusCounts = Record<DocumentStatus, number>;

export interface DocumentList {
  items: DocumentItem[];
  next_cursor: string | null;
  meta: { counts: StatusCounts };
}

export interface ListParams {
  scope?: Scope;
  q?: string;
  limit?: number;
  cursor?: string | null;
}

export function listDocuments(params: ListParams = {}): Promise<DocumentList> {
  const qs = new URLSearchParams();
  if (params.scope && params.scope !== 'all') qs.set('scope', params.scope);
  if (params.q) qs.set('q', params.q);
  if (params.limit) qs.set('limit', String(params.limit));
  if (params.cursor) qs.set('cursor', params.cursor);
  const query = qs.toString();
  return api<DocumentList>(`/documents${query ? `?${query}` : ''}`);
}

export const getDocument = (id: string) => api<DocumentDetail>(`/documents/${id}`);

export interface DocumentSection {
  /** Page of a PDF, block number of the other types; the `page` of a citation. */
  number: number;
  text: string;
}

export interface SectionPage {
  items: DocumentSection[];
  next_cursor: string | null;
}

export const getSections = (id: string, cursor?: string | null, limit = 50) => {
  const qs = new URLSearchParams({ limit: String(limit) });
  if (cursor) qs.set('cursor', cursor);
  return api<SectionPage>(`/documents/${id}/sections?${qs.toString()}`);
};

export const updateDocument = (id: string, patch: { title?: string; visibility?: Visibility }) =>
  api<DocumentItem>(`/documents/${id}`, { method: 'PATCH', body: patch });

export const deleteDocument = (id: string): Promise<void> =>
  api(`/documents/${id}`, { method: 'DELETE' });

export const downloadUrl = (id: string) => `/api/v1/documents/${id}/download`;

export interface UploadInput {
  file: File;
  title?: string;
  visibility: Visibility;
}

/** Multipart upload with progress (fraction 0..1), using XHR for upload events. */
export function uploadDocument(
  input: UploadInput,
  onProgress?: (fraction: number) => void,
): Promise<DocumentItem> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    form.append('file', input.file);
    form.append('visibility', input.visibility);
    if (input.title) form.append('title', input.title);

    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/v1/documents');
    xhr.withCredentials = true;
    xhr.setRequestHeader('Accept', 'application/json');
    const token = getCsrfToken();
    if (token) xhr.setRequestHeader('X-CSRF-Token', token);

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total);
    };
    xhr.onerror = () => reject(new Error('Upload failed. Check your connection and try again.'));
    xhr.onload = () => {
      let body: unknown = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        // Not JSON; fall back to the default error message.
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as DocumentItem);
      else reject(apiErrorFrom(xhr.status, body));
    };
    xhr.send(form);
  });
}
