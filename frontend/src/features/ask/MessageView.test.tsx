import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { MessageView, type UiMessage } from './MessageView';

function renderMessage(citations: UiMessage['citations']) {
  const message: UiMessage = {
    id: 'a1',
    role: 'assistant',
    text: 'Refunds take thirty days.',
    status: 'done',
    created_at: '2026-11-26T03:00:00Z',
    citations,
  };
  render(
    <MemoryRouter>
      <MessageView message={message} onRetry={() => undefined} retryDisabled={false} />
    </MemoryRouter>,
  );
  return within(screen.getByRole('list', { name: 'Sources' }));
}

describe('MessageView citations', () => {
  it('links a document chip to its detail view with the cited page', () => {
    const sources = renderMessage([
      {
        type: 'document',
        document_id: 'd1',
        document_title: 'Refund policy',
        page: 2,
        locator: 'Page 2',
      },
    ]);
    expect(sources.getByRole('link', { name: 'Refund policy' })).toHaveAttribute(
      'href',
      '/documents/d1?page=2',
    );
    expect(sources.getByText('Page 2')).toBeInTheDocument();
  });

  it('shows meeting and document chips together', () => {
    const sources = renderMessage([
      { type: 'meeting', meeting_id: 'm1', meeting_title: 'Weekly sync', at_ms: 65000 },
      {
        type: 'document',
        document_id: 'd1',
        document_title: 'Handbook',
        page: null,
        locator: null,
      },
    ]);
    expect(sources.getByRole('link', { name: 'Weekly sync' })).toHaveAttribute(
      'href',
      '/meetings/m1?t=65',
    );
    expect(sources.getByRole('button', { name: 'Jump to 01:05' })).toBeInTheDocument();
    expect(sources.getByRole('link', { name: 'Handbook' })).toHaveAttribute(
      'href',
      '/documents/d1',
    );
  });
});

describe('MessageView answer text', () => {
  const citations: UiMessage['citations'] = [
    {
      type: 'document',
      document_id: 'd1',
      document_title: 'Release checklist',
      page: 2,
      locator: 'section 2',
    },
    { type: 'meeting', meeting_id: 'm1', meeting_title: 'Release planning', at_ms: 65000 },
  ];

  function renderAnswer(text: string, extra: Partial<UiMessage> = {}) {
    const message: UiMessage = {
      id: 'a1',
      role: 'assistant',
      text,
      status: 'done',
      created_at: '2026-11-26T03:00:00Z',
      citations,
      ...extra,
    };
    return render(
      <MemoryRouter>
        <MessageView message={message} onRetry={() => undefined} retryDisabled={false} />
      </MemoryRouter>,
    );
  }

  it('turns [cN] markers into numbered links that open the same place as the chip', () => {
    renderAnswer('The plan is in the checklist [c1]. We also discussed it live [c2].');
    const first = screen.getByRole('link', { name: 'Source 1: Release checklist' });
    expect(first).toHaveTextContent('1');
    expect(first).toHaveAttribute('href', '/documents/d1?page=2');
    expect(screen.getByRole('link', { name: 'Source 2: Release planning' })).toHaveAttribute(
      'href',
      '/meetings/m1?t=65',
    );
    expect(screen.queryByText(/\[c1\]/)).not.toBeInTheDocument();
  });

  it('numbers markers in the order they appear, like the citation chips', () => {
    renderAnswer('Second source first [c2], then the first [c1].');
    expect(screen.getByRole('link', { name: 'Source 1: Release checklist' })).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: /^Source/ }).map((l) => l.textContent)).toEqual([
      '1',
      '2',
    ]);
  });

  it('highlights the matching chip while its marker is hovered or focused', () => {
    renderAnswer('See the checklist [c1].');
    const chip = within(screen.getByRole('list', { name: 'Sources' }))
      .getByRole('link', { name: 'Release checklist' })
      .closest('li') as HTMLElement;
    expect(chip).not.toHaveClass('border-accent');
    const marker = screen.getByRole('link', { name: 'Source 1: Release checklist' });
    fireEvent.mouseEnter(marker);
    expect(chip).toHaveClass('border-accent');
    fireEvent.mouseLeave(marker);
    expect(chip).not.toHaveClass('border-accent');
    fireEvent.focus(marker);
    expect(chip).toHaveClass('border-accent');
    expect(within(chip).getByText('1')).toBeInTheDocument();
  });

  it('renders markdown safely: headings, bold, lists and code, never raw html', () => {
    const { container } = renderAnswer(
      '## Login and accounts\n- Fix the **login** bug\n- Run `make test`\n\n<img src=x onerror="alert(1)">',
    );
    expect(screen.getByRole('heading', { name: 'Login and accounts' })).toBeInTheDocument();
    expect(screen.getAllByRole('listitem').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('login').tagName).toBe('STRONG');
    expect(screen.getByText('make test').tagName).toBe('CODE');
    expect(container.querySelector('img')).toBeNull();
    expect(screen.getByText(/<img src=x/)).toBeInTheDocument();
  });

  it('shows a plain badge for a marker whose source has not arrived yet', () => {
    renderAnswer('Still streaming [c1] and [c', { status: 'streaming', citations: [] });
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.getByText('1')).toBeInTheDocument();
    expect(screen.queryByText(/\[c$/)).not.toBeInTheDocument();
  });
});
