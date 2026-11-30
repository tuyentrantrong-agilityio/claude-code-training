import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { EmptyState } from '../../components/EmptyState';
import { PageHeader } from '../../components/PageHeader';
import { Switch } from '../../components/Switch';
import { useToast } from '../../components/toast-context';
import { errorText, useLoad } from '../../lib/useLoad';
import { card, cardTitle, emptyNote, primaryButton, subtleButton } from '../meetings/report-styles';
import { fmtSize } from '../meetings/upload-validation';
import {
  deleteDocument,
  downloadUrl,
  getDocument,
  updateDocument,
  type DocumentDetail,
  type DocumentItem,
} from './api';
import { DeleteDocumentModal } from './DeleteDocumentModal';
import { formatDate, STATUS_LABEL, STATUS_PILL, VISIBILITY_LABEL } from './document-meta';

const POLL_MS = 3000;
const field =
  'h-[38px] min-w-[220px] flex-1 rounded-control border border-line bg-surface px-3 text-ink';

function Rename({ doc, onSaved }: { doc: DocumentDetail; onSaved: (d: DocumentItem) => void }) {
  const toast = useToast();
  const [title, setTitle] = useState(doc.title);
  const [saving, setSaving] = useState(false);
  const changed = title.trim() !== '' && title.trim() !== doc.title;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!changed) return;
    setSaving(true);
    try {
      onSaved(await updateDocument(doc.id, { title: title.trim() }));
      toast('Title saved');
    } catch (err) {
      toast(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} className="flex flex-wrap items-center gap-2.5">
      <input
        type="text"
        aria-label="Title"
        value={title}
        maxLength={200}
        onChange={(e) => setTitle(e.target.value)}
        className={field}
      />
      <button type="submit" disabled={!changed || saving} className={primaryButton}>
        Save
      </button>
    </form>
  );
}

export default function DocumentPage() {
  const { id = '' } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const toast = useToast();
  const load = useCallback(() => getDocument(id), [id]);
  const { data, error, loading, reload, update } = useLoad(load);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);

  const processing = data?.status === 'processing';
  useEffect(() => {
    if (!processing) return;
    const timer = setInterval(reload, POLL_MS);
    return () => clearInterval(timer);
  }, [processing, reload]);

  if (loading) return <p className="text-muted">Loading document</p>;
  if (error !== null || !data) {
    return (
      <EmptyState
        title="Document not found"
        text="It may have been deleted or is not shared with you."
      >
        <Link to="/documents" className={subtleButton}>
          Back to documents
        </Link>
      </EmptyState>
    );
  }

  const cited = Number(params.get('page'));
  const citedLabel =
    Number.isInteger(cited) && cited > 0
      ? `${data.locator_kind === 'page' ? 'Page' : 'Section'} ${cited}`
      : null;

  const share = async (visibility: 'private' | 'org') => {
    const before = data.visibility;
    update((d) => ({ ...d, visibility }));
    try {
      await updateDocument(data.id, { visibility });
      toast(visibility === 'org' ? 'Shared with your organization' : 'Now only you can see it');
    } catch (err) {
      update((d) => ({ ...d, visibility: before }));
      toast(errorText(err));
    }
  };

  const remove = async () => {
    setBusy(true);
    try {
      await deleteDocument(data.id);
      toast('Document deleted');
      navigate('/documents');
    } catch (err) {
      setBusy(false);
      setConfirming(false);
      toast(errorText(err));
    }
  };

  return (
    <>
      <PageHeader title={data.title} subtitle={data.filename}>
        <a href={downloadUrl(data.id)} download className={`${subtleButton} h-[38px] no-underline`}>
          Download
        </a>
        {data.is_owner && (
          <button
            type="button"
            className={`${subtleButton} h-[38px]`}
            onClick={() => setConfirming(true)}
          >
            Delete
          </button>
        )}
      </PageHeader>
      <Link to="/documents" className="text-[0.9rem] text-accent no-underline hover:underline">
        Back to documents
      </Link>

      {citedLabel && (
        <p role="note" className="rounded-control bg-mark px-3 py-2 text-mark-ink">
          Ask cited this document at {citedLabel.toLowerCase()}.
        </p>
      )}

      <section className={`${card} flex flex-col gap-3`}>
        <h2 className={cardTitle}>Details</h2>
        <dl className="m-0 grid grid-cols-[max-content_1fr] gap-x-6 gap-y-1.5">
          <dt className="text-muted">Status</dt>
          <dd className="m-0">
            <span
              className={`rounded-full px-2.5 py-0.5 text-[0.78rem] font-semibold ${STATUS_PILL[data.status]}`}
            >
              {STATUS_LABEL[data.status]}
            </span>
            {data.status === 'failed' && (
              <span role="alert" className="ml-2 text-bad">
                {data.error ?? 'This document could not be indexed.'}
              </span>
            )}
          </dd>
          <dt className="text-muted">Owner</dt>
          <dd className="m-0">{data.is_owner ? 'You' : (data.owner_name ?? 'Someone')}</dd>
          <dt className="text-muted">Size</dt>
          <dd className="m-0">{fmtSize(data.size_bytes)}</dd>
          <dt className="text-muted">Added</dt>
          <dd className="m-0">{formatDate(data.created_at)}</dd>
          <dt className="text-muted">Indexed</dt>
          <dd className="m-0">
            {data.chunk_count} {data.chunk_count === 1 ? 'passage' : 'passages'}
          </dd>
          <dt className="text-muted">Who can see it</dt>
          <dd className="m-0 flex items-center gap-2.5">
            {data.is_owner ? (
              <>
                <Switch
                  checked={data.visibility === 'org'}
                  label="Share with the organization"
                  onChange={(next) => void share(next ? 'org' : 'private')}
                />
                {VISIBILITY_LABEL[data.visibility]}
              </>
            ) : (
              VISIBILITY_LABEL[data.visibility]
            )}
          </dd>
        </dl>
        {data.is_owner && <Rename key={data.updated_at} doc={data} onSaved={() => reload()} />}
      </section>

      <section className={`${card} flex flex-col gap-2`}>
        <h2 className={cardTitle}>Start of the text</h2>
        {data.preview ? (
          <p className="m-0 whitespace-pre-wrap">{data.preview}</p>
        ) : (
          <p className={emptyNote}>
            {data.status === 'processing'
              ? 'The text is being read.'
              : 'No text is indexed for this document.'}
          </p>
        )}
      </section>

      {confirming && (
        <DeleteDocumentModal
          title={data.title}
          busy={busy}
          onCancel={() => setConfirming(false)}
          onConfirm={() => void remove()}
        />
      )}
    </>
  );
}
