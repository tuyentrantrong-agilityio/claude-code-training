import { api } from '../../lib/api';

export type TokenStatus = 'active' | 'expired';

export interface AccessToken {
  id: string;
  name: string;
  prefix: string;
  status: TokenStatus;
  created_at: string;
  last_used_at: string | null;
  expires_at: string | null;
}

/** The create response also holds the plain token. It is returned only once. */
export interface CreatedToken extends AccessToken {
  token: string;
}

export type ExpiryDays = 30 | 90 | null;

export function listTokens() {
  return api<{ items: AccessToken[] }>('/me/tokens');
}

export function createToken(name: string, expiresInDays: ExpiryDays) {
  return api<CreatedToken>('/me/tokens', {
    method: 'POST',
    body: { name, expires_in_days: expiresInDays },
  });
}

export function revokeToken(id: string): Promise<void> {
  return api(`/me/tokens/${id}`, { method: 'DELETE' });
}

export const DELETE_ACCOUNT_PHRASE = 'delete my account';

/** Delete the signed-in account. The server checks the phrase again. */
export function deleteAccount(confirm: string): Promise<void> {
  return api('/me', { method: 'DELETE', body: { confirm } });
}
