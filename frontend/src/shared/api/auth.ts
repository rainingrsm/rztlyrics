import { request } from './client';

export interface Account {
  username: string;
}

export function readAccount(signal: AbortSignal) {
  return request<Account>('/auth/session', { signal });
}

export function authenticate(mode: 'login' | 'register', username: string, password: string, signal: AbortSignal) {
  return request<Account>(`/auth/${mode}`, {
    method: 'POST', headers: { 'X-RZT-Auth': '1' }, body: JSON.stringify({ username, password }), signal,
  });
}

export function closeSession(signal: AbortSignal) {
  return request<{ ok: boolean }>('/auth/logout', { method: 'POST', headers: { 'X-RZT-Auth': '1' }, signal });
}
