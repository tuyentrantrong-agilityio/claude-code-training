import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { EmptyState } from '../../components/EmptyState';
import { Icon } from '../../components/Icon';
import { PageHeader } from '../../components/PageHeader';
import { Switch } from '../../components/Switch';
import { useToast } from '../../components/toast-context';
import { errorText, useLoad } from '../../lib/useLoad';
import { fmtSize } from '../meetings/upload-validation';
import {
  deleteDocument,
  listDocuments,
  updateDocument,
  type DocumentItem,
  type Scope,
  type Visibility,
} from './api';
import { DeleteDocumentModal } from './DeleteDocumentModal';
import { DocumentUploadModal } from './DocumentUploadModal';
import { documentMeta, STATUS_LABEL, STATUS_PILL } from './document-meta';

const PAGE_SIZE = 20;
const SEARCH_DEBOUNCE_MS = 300;
const POLL_MS = 3000;

const TABS: { scope: Scope; label: string }[] = [
  { scope: 'all', label: 'All' },
  { scope: 'mine', label: 'Mine' },
  { scope: 'shared', label: 'Shared with me' },
];

const pill = 'rounded-full px-2.5 py-0.5 text-[0.78rem] font-semibold whitespace-nowrap';
const primaryButton =
  'inline-flex h-[38px] cursor-pointer items-center gap-2 rounded-control border-0 bg-accent px-4 font-semibold text-accent-ink';
const rowButton =
  'h-[32px] cursor-pointer rounded-control border border-line bg-surface px-3 text-[0.85rem] font-semibold text-ink hover:bg-sunken';

function parseScope(value: string | null): Scope {
  return TABS.find((t) => t.scope === value)?.scope ?? 'all';
}

interface RowProps {
  doc: DocumentItem;
  onShare: (doc: DocumentItem, visibility: Visibility) => void;
  onDelete: (doc: DocumentItem) => void;
}

function DocumentRow({ doc, onShare, onDelete }: RowProps) {
  const second =
    doc.status === 'failed'
      ? (doc.error ?? 'This document could not be indexed.')
      : doc.status === 'processing'
        ? 'Working on it: reading and indexing the text'
        : documentMeta(doc, fmtSize(doc.size_bytes));
  return (
    <div className="flex flex-wrap items-center gap-4 rounded-[14px] border border-line bg-surface px-4 py-3.5 shadow-card">
      <Link
        to={`/documents/${doc.id}`}
        className="flex min-w-0 flex-1 basis-[240px] flex-col gap-0.5 text-ink no-underline hover:underline"
      >
        <b className="truncate">{doc.title}</b>
        <span
          className={`truncate text-[0.9rem] ${doc.status === 'failed' ? 'text-bad' : 'text-muted'}`}
        >
          {second}
        </span>
      </Link>
      <span className={`${pill} ${STATUS_PILL[doc.status]}`}>{STATUS_LABEL[doc.status]}</span>
      {doc.is_owner ? (
        <label className="flex items-center gap-2 text-[0.85rem] text-muted">
          <Switch
            checked={doc.visibility === 'org'}
            label={`Share ${doc.title} with the organization`}
            onChange={(next) => onShare(doc, next ? 'org' : 'private')}
          />
          Shared
        </label>
      ) : (
        <span className={`${pill} bg-accent-soft text-accent`}>
          Shared by {doc.owner_name ?? 'a teammate'}
        </span>
      )}
      {doc.is_owner && (
        <button
          type="button"
          aria-label={`Delete ${doc.title}`}
          className={rowButton}
          onClick={() => onDelete(doc)}
        >
          Delete
        </button>
      )}
    </div>
  );
}

export default function DocumentsPage() {
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const scope = parseScope(params.get('scope'));
  const uploadOpen = params.get('upload') === '1';

  const [search, setSearch] = useState('');
  const [q, setQ] = useState('');
  const [more, setMore] = useState<{ owner: unknown; items: DocumentItem[]; next: string | null }>({
    owner: null,
    items: [],
    next: null,
  });
  const [loadingMore, setLoadingMore] = useState(false);
  const [toDelete, setToDelete] = useState<DocumentItem | null>(null);
  const [busy, setBusy] = useState(false);
  const [changes, setChanges] = useState<Record<string, Partial<DocumentItem>>>({});
  const [removed, setRemoved] = useState<string[]>([]);

  useEffect(() => {
    const timer = setTimeout(() => setQ(search.trim()), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [search]);

  const load = useCallback(() => listDocuments({ scope, q, limit: PAGE_SIZE }), [scope, q]);
  const { data, error, loading, reload } = useLoad(load);

  // More pages belong to the load they were fetched for; a new load drops them.
  const mine = more.owner === load ? more : null;
  const items = [...(data?.items ?? []), ...(mine?.items ?? [])]
    .filter((d) => !removed.includes(d.id))
    .map((d) => ({ ...d, ...changes[d.id] }));
  const next = mine ? mine.next : (data?.next_cursor ?? null);
  const counts = data?.meta.counts;

  // Poll while a document is still being indexed.
  const anyProcessing = items.some((d) => d.status === 'processing');
  useEffect(() => {
    if (!anyProcessing) return;
    const timer = setInterval(reload, POLL_MS);
    return () => clearInterval(timer);
  }, [anyProcessing, reload]);

  const updateParams = (change: (next: URLSearchParams) => void) =>
    setParams((prev) => {
      const nextParams = new URLSearchParams(prev);
      change(nextParams);
      return nextParams;
    });
  const closeUpload = useCallback(
    () =>
      setParams((prev) => {
        const nextParams = new URLSearchParams(prev);
        nextParams.delete('upload');
        return nextParams;
      }),
    [setParams],
  );

  const onUploaded = () => {
    toast('Upload started. Ask can cite it once it is ready.');
    setChanges({});
    setRemoved([]);
    setMore({ owner: null, items: [], next: null });
    closeUpload();
    reload();
  };

  const onShare = async (doc: DocumentItem, visibility: Visibility) => {
    setChanges((c) => ({ ...c, [doc.id]: { visibility } }));
    try {
      await updateDocument(doc.id, { visibility });
      toast(visibility === 'org' ? 'Shared with your organization' : 'Now only you can see it');
    } catch (err) {
      setChanges((c) => ({ ...c, [doc.id]: { visibility: doc.visibility } }));
      toast(errorText(err));
    }
  };

  const confirmDelete = async () => {
    const doc = toDelete;
    if (!doc) return;
    setBusy(true);
    try {
      await deleteDocument(doc.id);
      setRemoved((r) => [...r, doc.id]);
      toast('Document deleted');
    } catch (err) {
      toast(errorText(err));
    } finally {
      setBusy(false);
      setToDelete(null);
    }
  };

  const loadMore = async () => {
    if (!data || !next) return;
    setLoadingMore(true);
    try {
      const res = await listDocuments({ scope, q, limit: PAGE_SIZE, cursor: next });
      setMore((m) => {
        const kept = m.owner === load ? m.items : [];
        const seen = new Set([...data.items, ...kept].map((d) => d.id));
        return {
          owner: load,
          items: [...kept, ...res.items.filter((d) => !seen.has(d.id))],
          next: res.next_cursor,
        };
      });
    } catch (err) {
      toast(errorText(err));
    } finally {
      setLoadingMore(false);
    }
  };

  const total = counts ? counts.ready + counts.processing + counts.failed : null;
  const noDocumentsAtAll = total === 0 && q === '' && scope === 'all' && !loading && !error;

  return (
    <>
      <PageHeader title="Documents" subtitle="Reference files that Ask can cite">
        <button
          type="button"
          onClick={() => updateParams((p) => p.set('upload', '1'))}
          className={primaryButton}
        >
          <Icon name="up" />
          Upload
        </button>
      </PageHeader>

      {noDocumentsAtAll ? (
        <EmptyState
          title="No documents yet"
          text="Upload a TXT, MD, PDF or DOCX file. Ask can quote it next to your meetings, only for the people who may see it."
        >
          <button
            type="button"
            onClick={() => updateParams((p) => p.set('upload', '1'))}
            className={primaryButton}
          >
            <Icon name="up" />
            Upload
          </button>
        </EmptyState>
      ) : (
        <>
          <input
            type="search"
            aria-label="Search documents"
            placeholder="Search documents"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="h-[38px] min-w-[220px] rounded-control border border-line bg-surface px-3 text-ink"
          />

          <div
            role="tablist"
            aria-label="Document scope"
            className="flex gap-1 border-b border-line"
          >
            {TABS.map((t) => {
              const on = t.scope === scope;
              return (
                <button
                  key={t.scope}
                  type="button"
                  role="tab"
                  aria-selected={on}
                  onClick={() => updateParams((p) => p.set('scope', t.scope))}
                  className={`-mb-px cursor-pointer border-0 border-b-2 bg-transparent px-3.5 py-2 font-semibold ${
                    on
                      ? 'border-accent text-accent'
                      : 'border-transparent text-muted hover:text-ink'
                  }`}
                >
                  {t.label}
                </button>
              );
            })}
          </div>

          {loading && <p className="text-muted">Loading documents</p>}

          {error !== null && (
            <div role="alert" className="flex flex-wrap items-center gap-3 text-bad">
              <span>{errorText(error)}</span>
              <button type="button" onClick={reload} className={rowButton}>
                Retry
              </button>
            </div>
          )}

          {data && items.length === 0 && <p className="text-muted">Nothing in this view.</p>}

          {items.length > 0 && (
            <div className="flex flex-col gap-2.5">
              {items.map((d) => (
                <DocumentRow
                  key={d.id}
                  doc={d}
                  onShare={(doc, v) => void onShare(doc, v)}
                  onDelete={setToDelete}
                />
              ))}
            </div>
          )}

          {next && (
            <div className="flex justify-center">
              <button
                type="button"
                disabled={loadingMore}
                onClick={() => void loadMore()}
                className="h-[38px] cursor-pointer rounded-control border border-line bg-surface px-4 font-semibold text-ink hover:bg-sunken disabled:cursor-default disabled:opacity-60"
              >
                Load more
              </button>
            </div>
          )}
        </>
      )}

      {uploadOpen && <DocumentUploadModal onClose={closeUpload} onUploaded={onUploaded} />}
      {toDelete && (
        <DeleteDocumentModal
          title={toDelete.title}
          busy={busy}
          onCancel={() => setToDelete(null)}
          onConfirm={() => void confirmDelete()}
        />
      )}
    </>
  );
}
