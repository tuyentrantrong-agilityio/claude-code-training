import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { setCsrfToken } from '../../lib/api';
import { mockFetch } from '../../test-helpers';
import { DeleteAccountSection } from './DeleteAccountSection';

beforeEach(() => setCsrfToken('csrf-123'));
afterEach(() => {
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

const typeInto = (value: string) =>
  fireEvent.change(screen.getByLabelText('Type delete my account to confirm'), {
    target: { value },
  });
const button = () => screen.getByRole('button', { name: 'Delete account' });

describe('DeleteAccountSection', () => {
  it('stays disabled until the phrase is typed exactly', () => {
    render(<DeleteAccountSection onDeleted={vi.fn()} />);
    expect(button()).toBeDisabled();
    typeInto('delete my acount');
    expect(button()).toBeDisabled();
    typeInto('delete my account');
    expect(button()).toBeEnabled();
  });

  it('sends the phrase with the CSRF header and then calls onDeleted', async () => {
    const spy = mockFetch({ 'DELETE /me': { status: 204 } });
    const onDeleted = vi.fn();
    render(<DeleteAccountSection onDeleted={onDeleted} />);
    typeInto(' delete my account ');
    fireEvent.click(button());
    await waitFor(() => expect(onDeleted).toHaveBeenCalledTimes(1));
    const [url, init] = spy.mock.calls[0];
    expect(String(url)).toBe('/api/v1/me');
    expect(init?.method).toBe('DELETE');
    expect(JSON.parse(String(init?.body))).toEqual({ confirm: 'delete my account' });
    expect((init?.headers as Record<string, string>)['X-CSRF-Token']).toBe('csrf-123');
  });

  it('shows the server message and keeps the user signed in when it fails', async () => {
    mockFetch({
      'DELETE /me': {
        status: 409,
        body: {
          error: {
            code: 'last_owner',
            message: 'You are the only owner of Acme. Make another member an owner first.',
          },
        },
      },
    });
    const onDeleted = vi.fn();
    render(<DeleteAccountSection onDeleted={onDeleted} />);
    typeInto('delete my account');
    fireEvent.click(button());
    expect(await screen.findByRole('alert')).toHaveTextContent('only owner of Acme');
    expect(onDeleted).not.toHaveBeenCalled();
    expect(button()).toBeEnabled();
  });
});
