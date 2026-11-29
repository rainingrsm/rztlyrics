import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { accountAction, cabinetDestination, logoutAction, requireAccount } from './routes';

const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function routeRequest(path: string, form?: Record<string, string>) {
  const url = new URL(path, 'http://localhost');
  return {
    request: new Request(url, form ? { method: 'POST', body: new URLSearchParams(form) } : {}),
    url,
    pattern: url.pathname,
    params: {},
    context: undefined,
  };
}

describe('cabinet routes', () => {
  it.each([
    '/cabinet', '/cabinet/settings', '/projects/p-1/track', '/projects/p-1/edit', '/projects/p-1/result', '/projects/p-1/settings',
  ])('keeps %s as an internal destination', (path) => {
    expect(cabinetDestination(path)).toBe(path);
  });

  it.each([null, '/logout', 'https://example.com', '//example.com', '/projects/id/../edit', '/projects/id/edit?next=//example.com'])('falls back to the cabinet for %s', (path) => {
    expect(cabinetDestination(path)).toBe('/cabinet');
  });

  it('redirects guests to sign-in with the original project path', async () => {
    fetchMock.mockResolvedValueOnce(Response.json({}, { status: 401 }));

    await expect(requireAccount(routeRequest('/projects/p-1/edit'))).rejects.toMatchObject({
      status: 302,
      headers: new Headers({ Location: '/login?next=%2Fprojects%2Fp-1%2Fedit' }),
    });
  });

  it('keeps server unavailability separate from guest status', async () => {
    fetchMock.mockResolvedValueOnce(Response.json({}, { status: 503 }));

    await expect(requireAccount(routeRequest('/cabinet'))).rejects.toMatchObject({ status: 503 });
  });

  it('submits login credentials with the request guard and returns to the project', async () => {
    const password = 'a long test password';
    fetchMock.mockResolvedValueOnce(Response.json({ username: 'demo' }));

    const response = await accountAction('login')(routeRequest('/login?next=%2Fprojects%2Fp-1%2Fedit', { username: ' demo ', password }));

    expect(response).toMatchObject({ status: 302, headers: new Headers({ Location: '/projects/p-1/edit' }) });
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith('/api/v1/auth/login', expect.objectContaining({
      method: 'POST',
      credentials: 'same-origin',
      headers: new Headers({ 'X-RZT-Auth': '1', 'Content-Type': 'application/json' }),
      body: JSON.stringify({ username: 'demo', password }),
    }));
  });

  it.each([5, 65])('rejects registration with a %i-character password before sending it to the server', async (length) => {
    const response = await accountAction('register')(routeRequest('/register', { username: 'demo', password: '🙂'.repeat(length) }));

    expect(response).toEqual({ error: 'Пароль должен содержать от 6 до 64 символов.' });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([6, 64])('submits registration with a %i-character password', async (length) => {
    fetchMock.mockResolvedValueOnce(Response.json({ username: 'demo' }, { status: 201 }));
    const password = '🙂'.repeat(length);
    await expect(accountAction('register')(routeRequest('/register', { username: 'demo', password }))).resolves.toMatchObject({ status: 302 });
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/auth/register', expect.objectContaining({
      body: JSON.stringify({ username: 'demo', password }),
    }));
  });

  it('submits a legacy password longer than the registration limit for login', async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ username: 'demo' }));
    const password = 'a'.repeat(128);
    await expect(accountAction('login')(routeRequest('/login', { username: 'demo', password }))).resolves.toMatchObject({ status: 302 });
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/auth/login', expect.objectContaining({
      body: JSON.stringify({ username: 'demo', password }),
    }));
  });

  it('returns a server credential error to the form', async () => {
    const message = 'Неверный логин или пароль.';
    fetchMock.mockResolvedValueOnce(Response.json({ error: { code: 'INVALID_CREDENTIALS', message } }, { status: 401 }));

    await expect(accountAction('login')(routeRequest('/login', { username: 'demo', password: 'wrong password' }))).resolves.toEqual({ error: message });
  });

  it('ends the session before returning to the public page', async () => {
    fetchMock.mockResolvedValueOnce(Response.json({ ok: true }));

    await expect(logoutAction(routeRequest('/logout', {}))).resolves.toMatchObject({
      status: 302,
      headers: new Headers({ Location: '/' }),
    });
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith('/api/v1/auth/logout', expect.objectContaining({
      method: 'POST',
      headers: new Headers({ 'X-RZT-Auth': '1' }),
    }));
  });
});
