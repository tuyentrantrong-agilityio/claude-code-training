import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import App from '../../App';
import { mockFetch, ownerMe, signedOut, type Routes } from '../../test-helpers';

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('sign-in page', () => {
  it('shows the sign-in card and links to Google start', async () => {
    mockFetch(signedOut);
    renderAt('/sign-in');
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Sign in to Recapz' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Continue with Google' })).toHaveAttribute(
      'href',
      '/api/v1/auth/google/start',
    );
    expect(screen.queryByText(/This account is not invited/)).not.toBeInTheDocument();
  });

  it('shows the not invited message', async () => {
    mockFetch(signedOut);
    renderAt('/sign-in?error=not_invited');
    expect(await screen.findByText('This account is not invited.')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Ask an admin to invite that exact email address, then try again. No account was created.',
    );
  });

  it('redirects to /home when already signed in', async () => {
    mockFetch({ 'GET /me': { body: ownerMe } });
    renderAt('/sign-in');
    expect(await screen.findByRole('link', { name: 'Home' })).toHaveAttribute(
      'aria-current',
      'page',
    );
  });
});

describe('developer sign-in', () => {
  const config = (enabled: boolean) => ({
    'GET /auth/config': { body: { dev_login_enabled: enabled } },
  });

  it('is hidden when the API does not enable it', async () => {
    mockFetch({ ...signedOut, ...config(false) });
    renderAt('/sign-in');
    await screen.findByRole('link', { name: 'Continue with Google' });
    await waitFor(() => {
      expect(screen.queryByText('Developer sign-in')).not.toBeInTheDocument();
    });
    expect(screen.queryByText('local development only')).not.toBeInTheDocument();
  });

  it('is hidden when the config cannot be loaded', async () => {
    mockFetch(signedOut);
    renderAt('/sign-in');
    await screen.findByRole('link', { name: 'Continue with Google' });
    expect(screen.queryByText('Developer sign-in')).not.toBeInTheDocument();
  });

  it('shows the form under the Google button when enabled', async () => {
    mockFetch({ ...signedOut, ...config(true) });
    renderAt('/sign-in');
    expect(await screen.findByText('Developer sign-in')).toBeInTheDocument();
    expect(screen.getByText('local development only')).toBeInTheDocument();
    const google = screen.getByRole('link', { name: 'Continue with Google' });
    const form = screen.getByRole('form', { name: 'Developer sign-in' });
    expect(google.compareDocumentPosition(form) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeDisabled();
  });

  it('signs in with the email and opens Home', async () => {
    let signedIn = false;
    const spy = mockFetch({
      ...config(true),
      'GET /me': () => (signedIn ? { body: ownerMe } : signedOut['GET /me']),
      'POST /auth/dev-login': () => {
        signedIn = true;
        return { status: 204 };
      },
    } as Routes);
    renderAt('/sign-in');
    fireEvent.change(await screen.findByRole('textbox', { name: 'Email' }), {
      target: { value: 'demo@recapz.local' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByRole('link', { name: 'Home' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    const call = spy.mock.calls.find(([url]) => url === '/api/v1/auth/dev-login');
    expect(call?.[1]?.method).toBe('POST');
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ email: 'demo@recapz.local' });
  });

  it('shows the not invited message for an unknown email', async () => {
    mockFetch({
      ...signedOut,
      ...config(true),
      'POST /auth/dev-login': {
        status: 403,
        body: {
          error: { code: 'not_invited', message: 'This email is not invited.', details: {} },
        },
      },
    });
    renderAt('/sign-in');
    fireEvent.change(await screen.findByRole('textbox', { name: 'Email' }), {
      target: { value: 'stranger@example.com' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(await screen.findByText('This account is not invited.')).toBeInTheDocument();
  });
});

describe('route guard', () => {
  it('redirects signed-out users to /sign-in', async () => {
    const spy = mockFetch(signedOut);
    renderAt('/meetings');
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Sign in to Recapz' }),
    ).toBeInTheDocument();
    expect(spy).toHaveBeenCalledWith(
      '/api/v1/me',
      expect.objectContaining({ credentials: 'include' }),
    );
  });

  it('signs out through the API with the CSRF header and returns to /sign-in', async () => {
    const spy = mockFetch({
      'GET /me': { body: ownerMe },
      'POST /auth/sign-out': { status: 204 },
    });
    renderAt('/home');
    fireEvent.click(await screen.findByRole('button', { name: /Northwind Studio/ }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }));
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Sign in to Recapz' }),
    ).toBeInTheDocument();
    const call = spy.mock.calls.find(([url]) => url === '/api/v1/auth/sign-out');
    expect(call).toBeDefined();
    await waitFor(() => {
      expect((call?.[1]?.headers as Record<string, string>)['X-CSRF-Token']).toBe('csrf-123');
    });
  });
});
