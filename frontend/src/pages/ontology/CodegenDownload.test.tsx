// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ApiError, ontologyApi } from '../../api';
import { AuthContext } from '../../auth/context';
import { CAPABILITIES } from '../../auth/session';
import { LocaleProvider } from '../../i18n/locale';
import type { Ontology } from '../../types';
import CodegenDownload from './CodegenDownload';

vi.mock('../../api', async () => {
  const actual = await vi.importActual<typeof import('../../api')>('../../api');
  return { ...actual, ontologyApi: { ...actual.ontologyApi, downloadTypescript: vi.fn() } };
});

const published = { id: 7, name: 'Orders', version: '2.1', status: 'published' } as Ontology;

beforeEach(() => {
  window.history.replaceState({}, '', '/');
  vi.mocked(ontologyApi.downloadTypescript).mockReset().mockResolvedValue(undefined);
});
afterEach(cleanup);

function mount(
  ontology = published,
  can: (needed: string) => boolean = needed => needed === CAPABILITIES.read,
) {
  return render(<LocaleProvider><AuthContext.Provider value={{
    user: null, initializing: false, signIn: vi.fn(), signOut: vi.fn(), can,
  }}><CodegenDownload ontology={ontology} /></AuthContext.Provider></LocaleProvider>);
}

async function open() {
  fireEvent.click(screen.getByRole('button', { name: /下载 TypeScript/ }));
  return screen.findByRole('dialog');
}

describe('TypeScript delivery', () => {
  it('names the generated model and its complete token-aware SDK before downloading', async () => {
    mount();
    await open();
    expect(screen.getByText('生成来源：Orders v2.1')).toBeTruthy();
    expect(screen.getByText(/研判、解释、时间线客户端/)).toBeTruthy();
    expect(screen.getByText(/new FetchTransport\("", \(\) => accessToken\)/)).toBeTruthy();
    expect(screen.getByText(/不含凭据或实例数据/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /下载 \.ts 文件/ }));
    await waitFor(() => expect(ontologyApi.downloadTypescript).toHaveBeenCalledExactlyOnceWith(7));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it.each([
    ['draft', 'published'],
    ['reviewing', 'published'],
    ['deprecated', 'published'],
  ])('does not offer %s models', (status: Ontology['status']) => {
    mount({ ...published, status });
    expect(screen.queryByRole('button', { name: /下载 TypeScript/ })).toBeNull();
  });

  it.each([null, CAPABILITIES.write, CAPABILITIES.review, CAPABILITIES.publish])(
    'does not expose a protected download without read capability (%s)',
    capability => {
      mount(published, needed => needed === capability);
      expect(screen.queryByRole('button', { name: /下载 TypeScript/ })).toBeNull();
      expect(ontologyApi.downloadTypescript).not.toHaveBeenCalled();
    },
  );

  it('keeps the explanation open with the server refusal so the reader can retry', async () => {
    vi.mocked(ontologyApi.downloadTypescript).mockRejectedValueOnce(new ApiError('Source declarations changed'));
    mount();
    await open();
    fireEvent.click(screen.getByRole('button', { name: /下载 \.ts 文件/ }));
    expect(await screen.findByText('Source declarations changed')).toBeTruthy();
    expect(screen.getByRole('dialog')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /下载 \.ts 文件/ }));
    await waitFor(() => expect(ontologyApi.downloadTypescript).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('prevents repeated downloads while the file is being produced', async () => {
    let finish!: () => void;
    vi.mocked(ontologyApi.downloadTypescript).mockImplementationOnce(
      () => new Promise<void>(done => { finish = done; }),
    );
    mount();
    await open();
    const button = screen.getByRole('button', { name: /下载 \.ts 文件/ });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(ontologyApi.downloadTypescript).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: /取\s*消/ })).toHaveProperty('disabled', true);
    await act(async () => { finish(); });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('closes without requesting a file and speaks English when requested', async () => {
    window.history.replaceState({}, '', '/?lang=en');
    mount();
    fireEvent.click(screen.getByRole('button', { name: /Download TypeScript/ }));
    expect(await screen.findByText('Generate from: Orders v2.1')).toBeTruthy();
    expect(screen.getByRole('button', { name: /Download \.ts file/ })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Can\s*cel/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(ontologyApi.downloadTypescript).not.toHaveBeenCalled();
  });
});
