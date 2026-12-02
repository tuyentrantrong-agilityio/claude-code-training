import { useState, type FormEvent } from 'react';
import { useMe } from '../../app/useMe';
import { ApiError, api } from '../../lib/api';

/** Email sign-in for local demos. The API only offers it when DEV_LOGIN_ENABLED is true. */
export default function DevSignIn() {
  const { refresh } = useMe();
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!email.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api('/auth/dev-login', { method: 'POST', body: { email: email.trim() } });
      await refresh();
    } catch (e) {
      setError(
        e instanceof ApiError && e.code === 'not_invited'
          ? 'not_invited'
          : 'Developer sign-in did not work. Please try again.',
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      onSubmit={(e) => void onSubmit(e)}
      aria-labelledby="dev-sign-in-title"
      className="mt-1.5 flex w-full flex-col gap-2.5 border-t border-line pt-4 text-left"
    >
      <div className="flex items-baseline justify-between gap-2">
        <h2 id="dev-sign-in-title" className="text-[0.95rem]">
          Developer sign-in
        </h2>
        <span className="text-[0.78rem] text-muted">local development only</span>
      </div>
      <div className="flex gap-2">
        <input
          type="email"
          aria-label="Email"
          placeholder="demo@recapz.local"
          autoComplete="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          className="h-[38px] min-w-0 flex-1 rounded-control border border-line bg-surface px-3 text-ink"
        />
        <button
          type="submit"
          disabled={!email.trim() || busy}
          className="h-[38px] cursor-pointer rounded-control border border-line bg-surface px-3.5 font-semibold text-ink hover:bg-sunken disabled:cursor-default disabled:opacity-50"
        >
          Sign in
        </button>
      </div>
      {error === 'not_invited' && (
        <div
          role="alert"
          className="rounded-xl bg-sunken px-[15px] py-[11px] text-[0.88rem] text-muted"
        >
          <b>This account is not invited.</b> Ask an admin to invite that exact email address, then
          try again. No account was created.
        </div>
      )}
      {error && error !== 'not_invited' && (
        <div
          role="alert"
          className="rounded-xl bg-bad-bg px-[15px] py-[11px] text-[0.88rem] text-bad"
        >
          {error}
        </div>
      )}
    </form>
  );
}
