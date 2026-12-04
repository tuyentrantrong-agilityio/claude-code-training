import { useState, type FormEvent } from 'react';
import { useMe } from '../../app/useMe';
import { EmptyState } from '../../components/EmptyState';
import { Modal } from '../../components/Modal';
import { PageHeader } from '../../components/PageHeader';
import { useToast } from '../../components/toast-context';
import { errorText, useLoad } from '../../lib/useLoad';
import {
  card,
  cardTitle,
  dangerButton,
  primaryButton,
  subtleButton,
} from '../meetings/report-styles';
import {
  createToken,
  listTokens,
  revokeToken,
  type AccessToken,
  type CreatedToken,
  type ExpiryDays,
} from './api';
import { DeleteAccountSection } from './DeleteAccountSection';

const field =
  'h-[38px] rounded-control border border-line bg-surface px-3 text-ink disabled:opacity-60';

const EXPIRY_OPTIONS: { value: string; label: string; days: ExpiryDays }[] = [
  { value: '30', label: '30 days', days: 30 },
  { value: '90', label: '90 days', days: 90 },
  { value: 'never', label: 'Never', days: null },
];

function formatDate(iso: string | null): string {
  if (!iso) return '';
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString();
}

function details(token: AccessToken): string {
  const used = token.last_used_at ? `Last used ${formatDate(token.last_used_at)}` : 'Never used';
  const expiry = token.expires_at
    ? `${token.status === 'expired' ? 'Expired' : 'Expires'} ${formatDate(token.expires_at)}`
    : 'Never expires';
  return `Created ${formatDate(token.created_at)} . ${used} . ${expiry}`;
}

function NewTokenNotice({ created, onDone }: { created: CreatedToken; onDone: () => void }) {
  const toast = useToast();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(created.token);
      toast('Token copied');
    } catch {
      toast('Could not copy. Select the token and copy it by hand.');
    }
  };
  return (
    <section
      aria-label="New token"
      className={`${card} flex flex-col gap-2.5 border-accent-line bg-accent-soft`}
    >
      <h2 className={cardTitle}>Copy your new token now</h2>
      <p className="text-[0.9rem]">
        This is the only time <b>{created.name}</b> is shown. Store it somewhere safe; if you lose
        it, revoke it and create a new one.
      </p>
      <div className="flex flex-wrap items-center gap-2.5">
        <code
          data-testid="new-token"
          className="min-w-0 flex-1 rounded-control border border-line bg-surface px-3 py-2 text-[0.85rem] break-all select-all"
        >
          {created.token}
        </code>
        <button type="button" className={primaryButton} onClick={() => void copy()}>
          Copy
        </button>
        <button type="button" className={subtleButton} onClick={onDone}>
          Done
        </button>
      </div>
    </section>
  );
}

export default function TokensPage() {
  const toast = useToast();
  const { refresh } = useMe();
  const { data, error, loading, reload } = useLoad(listTokens);
  const [name, setName] = useState('');
  const [expiry, setExpiry] = useState('30');
  const [busy, setBusy] = useState(false);
  const [created, setCreated] = useState<CreatedToken | null>(null);
  const [toRevoke, setToRevoke] = useState<AccessToken | null>(null);

  const onCreate = async (e: FormEvent) => {
    e.preventDefault();
    const label = name.trim();
    if (!label || busy) return;
    setBusy(true);
    try {
      const days = EXPIRY_OPTIONS.find((o) => o.value === expiry)?.days ?? null;
      setCreated(await createToken(label, days));
      setName('');
      reload();
    } catch (err) {
      toast(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const onRevoke = async (token: AccessToken) => {
    setBusy(true);
    try {
      await revokeToken(token.id);
      toast(`Revoked ${token.name}`);
      setToRevoke(null);
      reload();
    } catch (err) {
      toast(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const items = data?.items ?? [];

  return (
    <div className="flex flex-col gap-[18px]">
      <PageHeader
        title="Personal access tokens"
        subtitle="Let Claude Code or Claude Desktop read your Recapz data"
      />

      <section className={`${card} flex flex-col gap-3`}>
        <h2 className={cardTitle}>Create a token</h2>
        <form onSubmit={(e) => void onCreate(e)} className="flex flex-wrap gap-2.5">
          <input
            type="text"
            aria-label="Token name"
            placeholder="For example: Claude Code on my laptop"
            maxLength={80}
            value={name}
            onChange={(e) => setName(e.target.value)}
            className={`${field} min-w-[220px] flex-1`}
          />
          <select
            aria-label="Expires"
            value={expiry}
            onChange={(e) => setExpiry(e.target.value)}
            className={field}
          >
            {EXPIRY_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <button
            type="submit"
            disabled={!name.trim() || busy}
            className={`${primaryButton} h-[38px]`}
          >
            Create token
          </button>
        </form>
        <p className="text-[0.85rem] text-muted">
          A token can only read what you can see in Recapz. It cannot change anything. Setup steps
          are in docs/recapz/11-mcp.md.
        </p>
      </section>

      {created && <NewTokenNotice created={created} onDone={() => setCreated(null)} />}

      <section className={`${card} flex flex-col gap-2.5`}>
        <h2 className={cardTitle}>Your tokens</h2>
        {error !== null && <p className="text-bad">{errorText(error)}</p>}
        {loading && error === null && <p className="text-muted">Loading...</p>}
        {!loading && error === null && items.length === 0 && (
          <EmptyState
            title="No tokens yet"
            text="Create one above, then add it to Claude Code or Claude Desktop."
          />
        )}
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {items.map((token) => (
            <li
              key={token.id}
              className="flex flex-wrap items-center gap-3 rounded-[14px] border border-line px-4 py-3"
            >
              <div className="flex min-w-0 flex-1 basis-[240px] flex-col gap-0.5">
                <b className="truncate">
                  {token.name} <code className="font-normal text-muted">{token.prefix}...</code>
                </b>
                <span className="text-[0.85rem] text-muted">{details(token)}</span>
              </div>
              {token.status === 'expired' && (
                <span className="rounded-full bg-sunken px-2.5 py-0.5 text-[0.78rem] font-semibold text-muted">
                  Expired
                </span>
              )}
              <button
                type="button"
                className={subtleButton}
                aria-label={`Revoke ${token.name}`}
                onClick={() => setToRevoke(token)}
              >
                Revoke
              </button>
            </li>
          ))}
        </ul>
      </section>

      <DeleteAccountSection onDeleted={refresh} />

      {toRevoke && (
        <Modal title="Revoke this token?" onClose={() => setToRevoke(null)}>
          <p>
            <b>{toRevoke.name}</b> stops working right away. Anything that uses it will lose access.
          </p>
          <div className="flex justify-end gap-2.5">
            <button type="button" className={subtleButton} onClick={() => setToRevoke(null)}>
              Cancel
            </button>
            <button
              type="button"
              className={dangerButton}
              disabled={busy}
              onClick={() => void onRevoke(toRevoke)}
            >
              Revoke token
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
