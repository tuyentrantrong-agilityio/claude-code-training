import { useState, type FormEvent } from 'react';
import { errorText } from '../../lib/useLoad';
import { card, cardTitle, dangerButton } from '../meetings/report-styles';
import { DELETE_ACCOUNT_PHRASE, deleteAccount } from './api';

const field =
  'h-[38px] rounded-control border border-line bg-surface px-3 text-ink disabled:opacity-60';

/** Typed confirmation, then DELETE /me. onDeleted runs after the server has removed the account. */
export function DeleteAccountSection({ onDeleted }: { onDeleted: () => void | Promise<void> }) {
  const [typed, setTyped] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ready = typed.trim() === DELETE_ACCOUNT_PHRASE;

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    setError(null);
    try {
      await deleteAccount(typed.trim());
      await onDeleted();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  };

  return (
    <section aria-label="Delete account" className={`${card} flex flex-col gap-3`}>
      <h2 className={cardTitle}>Delete account</h2>
      <p className="text-[0.9rem]">
        This signs you out everywhere and removes your personal access tokens, your private
        documents and your Ask conversations. Meetings you uploaded and documents shared with your
        organization stay, and show you as &quot;Former member&quot;. This cannot be undone.
      </p>
      <form onSubmit={(e) => void onSubmit(e)} className="flex flex-wrap items-center gap-2.5">
        <input
          type="text"
          aria-label="Type delete my account to confirm"
          placeholder={DELETE_ACCOUNT_PHRASE}
          autoComplete="off"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          className={`${field} min-w-[220px] flex-1`}
        />
        <button type="submit" disabled={!ready || busy} className={`${dangerButton} h-[38px]`}>
          Delete account
        </button>
      </form>
      {error !== null && (
        <p role="alert" className="text-bad">
          {error}
        </p>
      )}
    </section>
  );
}
