import { render, screen, within } from '@testing-library/react';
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
