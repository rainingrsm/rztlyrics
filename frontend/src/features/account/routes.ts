import { redirect, type ActionFunctionArgs, type LoaderFunctionArgs } from 'react-router-dom';
import { authenticate, closeSession, readAccount } from '../../shared/api/auth';
import { ApiError } from '../../shared/api/client';

export const CABINET_PATH = '/cabinet';
export const CABINET_SETTINGS_PATH = `${CABINET_PATH}/settings`;
export const PASSWORD_MIN_LENGTH = 6;
export const REGISTER_PASSWORD_MAX_LENGTH = 64;
export const LOGIN_PASSWORD_MAX_LENGTH = 128;

export function cabinetDestination(next: string | null) {
  if (next && (next === CABINET_PATH || next === CABINET_SETTINGS_PATH
    || /^\/projects\/[\w%-]+\/(track|edit|result|settings)$/.test(next))) return next;
  return CABINET_PATH;
}

export async function requireAccount({ request }: LoaderFunctionArgs) {
  try {
    return await readAccount(request.signal);
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      const { pathname } = new URL(request.url);
      throw redirect(`/login?${new URLSearchParams({ next: pathname })}`);
    }
    throw error;
  }
}

export function accountAction(mode: 'login' | 'register') {
  return async ({ request }: ActionFunctionArgs) => {
    const data = await request.formData();
    const username = String(data.get('username') ?? '').trim();
    const password = String(data.get('password') ?? '');
    const passwordLength = [...password].length;
    const maxLength = mode === 'register' ? REGISTER_PASSWORD_MAX_LENGTH : LOGIN_PASSWORD_MAX_LENGTH;
    if (!/^[A-Za-z0-9_.-]{3,32}$/.test(username)) {
      return { error: 'Введите от 3 до 32 символов: латинские буквы, цифры, точку, дефис или подчёркивание.' };
    }
    if (passwordLength < PASSWORD_MIN_LENGTH || passwordLength > maxLength) {
      return { error: mode === 'register' ? `Пароль должен содержать от ${PASSWORD_MIN_LENGTH} до ${maxLength} символов.` : 'Проверьте пароль.' };
    }
    try {
      await authenticate(mode, username, password, request.signal);
      return redirect(cabinetDestination(new URL(request.url).searchParams.get('next')));
    } catch (error) {
      request.signal.throwIfAborted();
      return { error: error instanceof ApiError ? error.message : 'Не удалось связаться с сервером. Попробуйте ещё раз.' };
    }
  };
}

export async function logoutAction({ request }: ActionFunctionArgs) {
  try {
    await closeSession(request.signal);
    return redirect('/');
  } catch (error) {
    request.signal.throwIfAborted();
    return { error: error instanceof ApiError ? error.message : 'Не удалось выйти. Попробуйте ещё раз.' };
  }
}
