import { useEffect, useRef, useState } from 'react';
import { Markdown } from '../../lib/Markdown';
import { errorText } from '../../lib/useLoad';
import { card, cardTitle, emptyNote, subtleButton } from '../meetings/report-styles';
import { getSections, type DocumentSection, type DocumentStatus } from './api';

interface DocumentSectionsProps {
  id: string;
  status: DocumentStatus;
  /** Changes when the document is re-indexed, so the sections are loaded again. */
  version: string;
  kind: 'page' | 'section';
  filename: string;
  /** The section or page opened from an Ask citation, if any. */
  cited: number | null;
}

interface Loaded {
  key: string;
  items: DocumentSection[];
  next: string | null;
  error: string | null;
}

/** The extracted sections of a document, with the cited one scrolled into view and marked. */
export function DocumentSections({
  id,
  status,
  version,
  kind,
  filename,
  cited,
}: DocumentSectionsProps) {
  const key = `${id}|${status}|${version}`;
  const [data, setData] = useState<Loaded | null>(null);
  const [busy, setBusy] = useState(false);
  const scrolled = useRef<string | null>(null);
  const current = data?.key === key ? data : null;
  const label = kind === 'page' ? 'Page' : 'Section';
  const isMarkdown = filename.toLowerCase().endsWith('.md');

  // First page. Nothing is indexed while a document is processing or when it failed.
  useEffect(() => {
    if (status !== 'ready') return;
    let cancelled = false;
    getSections(id)
      .then((page) => {
        if (!cancelled) setData({ key, items: page.items, next: page.next_cursor, error: null });
      })
      .catch((e: unknown) => {
        if (!cancelled) setData({ key, items: [], next: null, error: errorText(e) });
      });
    return () => {
      cancelled = true;
    };
  }, [id, key, status]);

  const loadMore = async () => {
    if (!current?.next || busy) return;
    setBusy(true);
    try {
      const page = await getSections(id, current.next);
      setData((d) =>
        d && d.key === key
          ? { ...d, items: [...d.items, ...page.items], next: page.next_cursor }
          : d,
      );
    } catch (e) {
      setData((d) => (d && d.key === key ? { ...d, error: errorText(e) } : d));
    } finally {
      setBusy(false);
    }
  };

  // A citation can point past the first page of sections: keep loading until it is there.
  const found = cited !== null && current?.items.some((s) => s.number === cited);
  const wantMore = cited !== null && !found && current?.next && !current.error;
  const loadMoreRef = useRef(loadMore);
  useEffect(() => {
    loadMoreRef.current = loadMore;
  });
  useEffect(() => {
    if (wantMore && !busy) void loadMoreRef.current();
  }, [wantMore, busy, current?.next]);

  useEffect(() => {
    if (cited === null || !found || scrolled.current === `${key}|${cited}`) return;
    scrolled.current = `${key}|${cited}`;
    document.getElementById(`section-${cited}`)?.scrollIntoView?.({ block: 'start' });
  }, [cited, found, key]);

  let body;
  if (status !== 'ready') {
    body = (
      <p className={emptyNote}>
        {status === 'processing'
          ? 'The text is being read.'
          : 'No text is indexed for this document.'}
      </p>
    );
  } else if (!current) {
    body = <p className={emptyNote}>Loading text</p>;
  } else if (current.items.length === 0 && !current.error) {
    body = <p className={emptyNote}>No text is indexed for this document.</p>;
  } else {
    body = (
      <>
        <ol className="m-0 flex list-none flex-col gap-3 p-0" aria-label="Sections">
          {current.items.map((s) => {
            const on = s.number === cited;
            return (
              <li
                key={s.number}
                id={`section-${s.number}`}
                aria-current={on ? 'location' : undefined}
                className={`scroll-mt-4 rounded-control border p-3.5 ${
                  on
                    ? 'border-accent bg-accent-soft shadow-[0_0_0_2px_var(--color-accent)]'
                    : 'border-line'
                }`}
              >
                <div className="mb-1.5 flex items-center gap-2 text-[0.8rem] text-muted">
                  <span className="font-semibold">
                    {label} {s.number}
                  </span>
                  {on && (
                    <span className="rounded-md bg-mark px-[7px] py-px text-xs font-medium text-mark-ink">
                      Cited by Ask
                    </span>
                  )}
                </div>
                {isMarkdown ? (
                  <Markdown text={s.text} />
                ) : (
                  <p className="m-0 whitespace-pre-wrap">{s.text}</p>
                )}
              </li>
            );
          })}
        </ol>
        {current.error && (
          <p role="alert" className="m-0 text-bad">
            {current.error}
          </p>
        )}
        {current.next && (
          <div>
            <button
              type="button"
              className={subtleButton}
              disabled={busy}
              onClick={() => void loadMore()}
            >
              Load more sections
            </button>
          </div>
        )}
      </>
    );
  }

  return (
    <section className={`${card} flex flex-col gap-3`}>
      <h2 className={cardTitle}>{kind === 'page' ? 'Pages' : 'Sections'}</h2>
      {body}
    </section>
  );
}
