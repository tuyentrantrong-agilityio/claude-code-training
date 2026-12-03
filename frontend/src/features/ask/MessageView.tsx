import { useState } from 'react';
import { Link } from 'react-router-dom';
import { TimeStamp } from '../../components/TimeStamp';
import { subtleButton } from '../meetings/report-styles';
import { Markdown } from '../../lib/Markdown';
import { citeOrder } from '../../lib/markdown-parse';
import type { ChatMessage, Citation } from './api';

export interface UiMessage extends ChatMessage {
  /** Error text for a failed answer (from the stream); history has none. */
  error?: string;
}

const chip =
  'inline-flex items-center gap-1.5 rounded-full border border-accent-line bg-accent-soft py-0.5 pr-1.5 pl-1.5 text-[0.82rem] transition-shadow';
const chipOn = 'border-accent shadow-[0_0_0_2px_var(--color-accent)]';
const chipLink = 'font-semibold text-accent no-underline hover:underline';
const badge =
  'inline-flex h-[1.15rem] min-w-[1.15rem] items-center justify-center rounded-full bg-accent px-1 text-[0.7rem] leading-none font-bold text-accent-ink';

/** Where a citation leads: the document section or the moment in the meeting. */
function citationHref(c: Citation): string | null {
  if (c.document_id) return `/documents/${c.document_id}${c.page ? `?page=${c.page}` : ''}`;
  if (!c.meeting_id) return null;
  return `/meetings/${c.meeting_id}?t=${Math.floor((c.at_ms ?? 0) / 1000)}`;
}

function citationName(c: Citation): string {
  return (c.document_id ? c.document_title : c.meeting_title) ?? 'Source';
}

interface HighlightProps {
  active: number | null;
  onActive: (index: number | null) => void;
}

function Citations({ message, active, onActive }: { message: UiMessage } & HighlightProps) {
  if (message.citations.length === 0) return null;
  return (
    <ul className="m-0 mt-2.5 flex list-none flex-wrap gap-2 p-0" aria-label="Sources">
      {message.citations.map((c, i) => {
        const cls = `${chip} ${active === i ? chipOn : ''}`;
        const hover = { onMouseEnter: () => onActive(i), onMouseLeave: () => onActive(null) };
        if (c.document_id) {
          return (
            <li
              key={`${c.document_id}-${c.page}-${i}`}
              id={`${message.id}-source-${i + 1}`}
              className={`${cls} pr-3`}
              {...hover}
            >
              <span className={badge} aria-hidden="true">
                {i + 1}
              </span>
              <Link to={citationHref(c) ?? '#'} className={chipLink}>
                {c.document_title ?? 'Document'}
              </Link>
              {c.locator && (
                <span className="rounded-md bg-mark px-[7px] py-px text-xs font-medium text-mark-ink">
                  {c.locator}
                </span>
              )}
            </li>
          );
        }
        if (!c.meeting_id) return null;
        const at = (c.at_ms ?? 0) / 1000;
        return (
          <li
            key={`${c.meeting_id}-${c.at_ms}-${i}`}
            id={`${message.id}-source-${i + 1}`}
            className={cls}
            {...hover}
          >
            <span className={badge} aria-hidden="true">
              {i + 1}
            </span>
            <Link to={citationHref(c) ?? '#'} className={chipLink}>
              {c.meeting_title}
            </Link>
            <TimeStamp meetingId={c.meeting_id} at={at} />
          </li>
        );
      })}
    </ul>
  );
}

/** Small numbered marker inside the answer text; it opens the same place as its chip. */
function CiteMarker({
  number,
  citation,
  onActive,
}: { number: number; citation: Citation | undefined } & Pick<HighlightProps, 'onActive'>) {
  const base =
    'mx-0.5 inline-flex h-[1.1rem] min-w-[1.1rem] items-center justify-center rounded-full px-1 align-super text-[0.68rem] leading-none font-bold no-underline';
  const href = citation ? citationHref(citation) : null;
  if (!citation || !href) {
    return <span className={`${base} bg-sunken text-muted`}>{number}</span>;
  }
  return (
    <Link
      to={href}
      className={`${base} bg-accent text-accent-ink hover:opacity-85`}
      aria-label={`Source ${number}: ${citationName(citation)}`}
      title={citationName(citation)}
      onMouseEnter={() => onActive(number - 1)}
      onMouseLeave={() => onActive(null)}
      onFocus={() => onActive(number - 1)}
      onBlur={() => onActive(null)}
    >
      {number}
    </Link>
  );
}

interface MessageViewProps {
  message: UiMessage;
  onRetry: () => void;
  retryDisabled: boolean;
}

export function MessageView({ message, onRetry, retryDisabled }: MessageViewProps) {
  if (message.role === 'user') {
    return (
      <div className="flex justify-end">
        <p className="m-0 max-w-[80%] rounded-[14px] bg-accent px-3.5 py-2.5 whitespace-pre-wrap text-accent-ink">
          {message.text}
        </p>
      </div>
    );
  }

  return <AssistantMessage message={message} onRetry={onRetry} retryDisabled={retryDisabled} />;
}

function AssistantMessage({ message, onRetry, retryDisabled }: MessageViewProps) {
  const [active, setActive] = useState<number | null>(null);
  const order = citeOrder(message.text);
  const thinking = message.status === 'streaming' && message.text === '';
  return (
    <div className="flex">
      <div className="max-w-[88%] rounded-[14px] border border-line bg-surface px-3.5 py-2.5 shadow-card">
        {thinking && <p className="m-0 text-muted">Thinking...</p>}
        {message.text !== '' && (
          <Markdown
            text={message.text}
            streaming={message.status === 'streaming'}
            renderCite={(label) => {
              const n = order.indexOf(label) + 1;
              return (
                <CiteMarker number={n} citation={message.citations[n - 1]} onActive={setActive} />
              );
            }}
          />
        )}
        {message.status === 'failed' && (
          <div role="alert" className="flex flex-wrap items-center gap-3 text-bad">
            <span>{message.error ?? 'This answer could not be completed.'}</span>
            <button
              type="button"
              className={subtleButton}
              onClick={onRetry}
              disabled={retryDisabled}
            >
              Retry
            </button>
          </div>
        )}
        {message.status !== 'failed' && (
          <Citations message={message} active={active} onActive={setActive} />
        )}
      </div>
    </div>
  );
}
