import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { SessionContext } from '../../app/useMe';
import { ToastProvider } from '../../components/Toast';
import { setCsrfToken } from '../../lib/api';
import { mockFetch, ownerMe } from '../../test-helpers';
import TokensPage from './TokensPage';

const existing = {
  id: 't1',
  name: 'Laptop',
  prefix: 'rcz_AbCdEf',
  status: 'active',
  created_at: '2026-11-01T10:00:00Z',
  last_used_at: null,
  expires_at: null,
};
const expired = {
  ...existing,
  id: 't2',
  name: 'Old one',
  prefix: 'rcz_ZzYyXx',
  status: 'expired',
  last_used_at: '2026-11-02T10:00:00Z',
  expires_at: '2026-12-01T10:00:00Z',
};

function renderPage() {
  return render(
    <MemoryRouter>
      <SessionContext.Provider
        value={{ status: 'signed-in', me: ownerMe, refresh: vi.fn(), signOut: vi.fn() }}
      >
        <ToastProvider>
          <TokensPage />
        </ToastProvider>
      </SessionContext.Provider>
    </MemoryRouter>,
  );
}

beforeEach(() => setCsrfToken('csrf-123'));
afterEach(() => {
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

describe('TokensPage', () => {
  it('lists tokens with prefix, usage and expiry, never a full token', async () => {
    mockFetch({ 'GET /me/tokens': { body: { items: [existing, expired] } } });
    renderPage();
    expect(
      screen.getByRole('heading', { level: 1, name: 'Personal access tokens' }),
    ).toBeInTheDocument();
    expect(await screen.findByText('Laptop')).toBeInTheDocument();
    expect(screen.getByText('rcz_AbCdEf...')).toBeInTheDocument();
    expect(screen.getByText(/Never used . Never expires/)).toBeInTheDocument();
    expect(screen.getByText('Expired')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Revoke Old one' })).toBeInTheDocument();
  });

  it('offers account deletion below the tokens', async () => {
    mockFetch({ 'GET /me/tokens': { body: { items: [] } } });
    renderPage();
    expect(await screen.findByRole('region', { name: 'Delete account' })).toBeInTheDocument();
  });

  it('shows an empty state without tokens', async () => {
    mockFetch({ 'GET /me/tokens': { body: { items: [] } } });
    renderPage();
    expect(await screen.findByText('No tokens yet')).toBeInTheDocument();
  });

  it('creates a token, shows the plain value once and sends name and expiry', async () => {
    let listed = [existing];
    const plain = 'rcz_plain-secret-value';
    const spy = mockFetch({
      'GET /me/tokens': () => ({ body: { items: listed } }),
      'POST /me/tokens': (init) => {
        const sent = JSON.parse(String(init.body)) as { name: string };
        listed = [{ ...existing, id: 't9', name: sent.name }, ...listed];
        return { status: 201, body: { ...existing, id: 't9', name: sent.name, token: plain } };
      },
    });
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    renderPage();
    await screen.findByText('Laptop');

    const create = screen.getByRole('button', { name: 'Create token' });
    expect(create).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Token name'), { target: { value: ' Claude Code ' } });
    fireEvent.change(screen.getByLabelText('Expires'), { target: { value: '90' } });
    fireEvent.click(create);

    const notice = await screen.findByRole('region', { name: 'New token' });
    expect(within(notice).getByTestId('new-token')).toHaveTextContent(plain);
    const post = spy.mock.calls.find(([, i]) => i?.method === 'POST');
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({
      name: 'Claude Code',
      expires_in_days: 90,
    });
    expect(await screen.findByRole('button', { name: 'Revoke Claude Code' })).toBeInTheDocument();
    expect(screen.getByLabelText('Token name')).toHaveValue('');

    fireEvent.click(within(notice).getByRole('button', { name: 'Copy' }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(plain));

    fireEvent.click(within(notice).getByRole('button', { name: 'Done' }));
    expect(screen.queryByText(plain)).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'New token' })).not.toBeInTheDocument();
  });

  it('sends a null expiry for Never', async () => {
    const spy = mockFetch({
      'GET /me/tokens': { body: { items: [] } },
      'POST /me/tokens': { status: 201, body: { ...existing, token: 'rcz_x' } },
    });
    renderPage();
    await screen.findByText('No tokens yet');
    fireEvent.change(screen.getByLabelText('Token name'), { target: { value: 'Forever' } });
    fireEvent.change(screen.getByLabelText('Expires'), { target: { value: 'never' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create token' }));
    await screen.findByTestId('new-token');
    const post = spy.mock.calls.find(([, i]) => i?.method === 'POST');
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ name: 'Forever', expires_in_days: null });
  });

  it('revokes after confirmation and reloads the list', async () => {
    let listed = [existing];
    const spy = mockFetch({
      'GET /me/tokens': () => ({ body: { items: listed } }),
      'DELETE /me/tokens/t1': () => {
        listed = [];
        return { status: 204 };
      },
    });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Revoke Laptop' }));
    const dialog = screen.getByRole('dialog', { name: 'Revoke this token?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(spy.mock.calls.some(([, i]) => i?.method === 'DELETE')).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: 'Revoke Laptop' }));
    fireEvent.click(screen.getByRole('button', { name: 'Revoke token' }));
    expect(await screen.findByText('No tokens yet')).toBeInTheDocument();
    expect(
      spy.mock.calls.some(
        ([u, i]) => String(u) === '/api/v1/me/tokens/t1' && i?.method === 'DELETE',
      ),
    ).toBe(true);
  });

  it('shows the API error when creating fails', async () => {
    mockFetch({
      'GET /me/tokens': { body: { items: [] } },
      'POST /me/tokens': {
        status: 400,
        body: { error: { code: 'validation_error', message: 'Request validation failed' } },
      },
    });
    renderPage();
    await screen.findByText('No tokens yet');
    fireEvent.change(screen.getByLabelText('Token name'), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create token' }));
    expect(await screen.findByText('Request validation failed')).toBeInTheDocument();
    expect(screen.queryByTestId('new-token')).not.toBeInTheDocument();
  });
});
