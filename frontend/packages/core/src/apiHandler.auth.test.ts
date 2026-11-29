import { afterEach, describe, expect, it, vi } from 'vitest';
import axios from 'axios';
import { ApiHandler } from './apiHandler';

vi.mock('axios', () => {
  const handlers: {
    request?: (config: Record<string, unknown>) => unknown;
    responseError?: (error: unknown) => unknown;
  } = {};
  const instance = {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
    request: vi.fn(),
    interceptors: {
      request: {
        use: (fn: (config: Record<string, unknown>) => unknown) => {
          handlers.request = fn;
        },
      },
      response: {
        use: (_ok: unknown, err: (error: unknown) => unknown) => {
          handlers.responseError = err;
        },
      },
    },
  };
  return {
    default: {
      create: () => instance,
      __handlers: handlers,
      __instance: instance,
    },
  };
});

describe('ApiHandler auth headers', () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it('sends X-User-Id as the user email', () => {
    const handler = new ApiHandler({ baseURL: 'http://localhost:8000' });
    handler.setUser({
      id: 'google-sub',
      email: 'artist@studio.com',
      token: 'tok',
    });
    const axiosMock = axios as unknown as {
      __handlers: {
        request: (config: Record<string, unknown>) => {
          headers: Record<string, string>;
        };
      };
    };
    const config = axiosMock.__handlers.request({
      headers: {} as Record<string, string>,
    });
    expect(config.headers.Authorization).toBe('Bearer tok');
    expect(config.headers['X-User-Id']).toBe('artist@studio.com');
  });

  it('retries once after a successful refresh on 401', async () => {
    const handler = new ApiHandler({ baseURL: 'http://localhost:8000' });
    handler.setUser({
      id: 'artist@studio.com',
      email: 'artist@studio.com',
      token: 'old',
    });
    const refresh = vi.fn().mockResolvedValue('new-token');
    handler.setAuthRefreshHandler(refresh);

    const axiosMock = axios as unknown as {
      __handlers: {
        responseError: (error: unknown) => Promise<unknown>;
      };
      __instance: {
        request: ReturnType<typeof vi.fn>;
      };
    };
    axiosMock.__instance.request.mockResolvedValue({ data: { ok: true } });

    const result = await axiosMock.__handlers.responseError({
      response: { status: 401 },
      config: {
        url: '/projects/user/artist@studio.com',
        headers: {},
      },
    });

    expect(refresh).toHaveBeenCalledTimes(1);
    expect(axiosMock.__instance.request).toHaveBeenCalled();
    expect(result).toEqual({ data: { ok: true } });
  });
});

describe('ApiHandler ShotGrid session calls', () => {
  const axiosMock = axios as unknown as {
    __handlers: {
      responseError: (error: unknown) => Promise<unknown>;
    };
    __instance: {
      post: ReturnType<typeof vi.fn>;
    };
  };

  afterEach(() => {
    vi.clearAllMocks();
  });

  it('refreshes with the cookie and CSRF header, never a token in the body', async () => {
    const handler = new ApiHandler({ baseURL: 'http://localhost:8000' });
    axiosMock.__instance.post.mockResolvedValue({ data: { token: 'new' } });

    await handler.refreshAuth();

    expect(axiosMock.__instance.post).toHaveBeenCalledWith(
      '/auth/refresh',
      undefined,
      { withCredentials: true, headers: { 'X-DNA-CSRF': '1' } }
    );
  });

  it('shares one refresh request between concurrent callers', async () => {
    const handler = new ApiHandler({ baseURL: 'http://localhost:8000' });
    let resolve: (value: unknown) => void = () => {};
    axiosMock.__instance.post.mockReturnValue(
      new Promise((r) => {
        resolve = r;
      })
    );

    const first = handler.refreshAuth();
    const second = handler.refreshAuth();
    resolve({ data: { token: 'new' } });

    expect(await first).toEqual(await second);
    expect(axiosMock.__instance.post).toHaveBeenCalledTimes(1);
  });

  it('logs in and out with credentials so the cookie is set and cleared', async () => {
    const handler = new ApiHandler({ baseURL: 'http://localhost:8000' });
    axiosMock.__instance.post.mockResolvedValue({ data: {} });

    await handler.login('artist', 'secret');
    await handler.logout();

    expect(axiosMock.__instance.post).toHaveBeenNthCalledWith(
      1,
      '/auth/login',
      { username: 'artist', password: 'secret', auth_token: undefined },
      { withCredentials: true }
    );
    expect(axiosMock.__instance.post).toHaveBeenNthCalledWith(
      2,
      '/auth/logout',
      undefined,
      { withCredentials: true, headers: { 'X-DNA-CSRF': '1' } }
    );
  });

  it('reports 403 responses to the forbidden handler', async () => {
    const handler = new ApiHandler({ baseURL: 'http://localhost:8000' });
    const forbidden = vi.fn();
    handler.setForbiddenHandler(forbidden);

    await expect(
      axiosMock.__handlers.responseError({
        response: { status: 403 },
        config: { url: '/projects/85/glossary', headers: {} },
      })
    ).rejects.toBeDefined();

    expect(forbidden).toHaveBeenCalledTimes(1);
  });

  it('does not treat a refused auth call as a permission problem', async () => {
    const handler = new ApiHandler({ baseURL: 'http://localhost:8000' });
    const forbidden = vi.fn();
    handler.setForbiddenHandler(forbidden);

    await expect(
      axiosMock.__handlers.responseError({
        response: { status: 403 },
        config: { url: '/auth/refresh', headers: {} },
      })
    ).rejects.toBeDefined();

    expect(forbidden).not.toHaveBeenCalled();
  });
});
