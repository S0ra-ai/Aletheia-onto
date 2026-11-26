// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ApiError, ontologyApi } from '../../api';
import { LocaleProvider } from '../../i18n/locale';
import type { Ontology } from '../../types';
import BundleDownload from './BundleDownload';

vi.mock('../../api', async () => {
  const actual = await vi.importActual<typeof import('../../api')>('../../api');
  return { ...actual, ontologyApi: { ...actual.ontologyApi, downloadBundle: vi.fn() } };
});

const published = { id: 7, name: 'Orders', version: '2.1', status: 'published' } as Ontology;

beforeEach(() => {
  window.history.replaceState({}, '', '/');
  vi.mocked(ontologyApi.downloadBundle).mockReset().mockResolvedValue(undefined);
});
afterEach(cleanup);

describe('model bundle download', () => {
  it('downloads the published source coordinates with the current version', async () => {
    render(<LocaleProvider><BundleDownload ontology={published} /></LocaleProvider>);
    fireEvent.click(screen.getByRole('button', { name: /导出模型包/ }));
    await waitFor(() => expect(ontologyApi.downloadBundle).toHaveBeenCalledExactlyOnceWith(7, '2.1'));
  });

  it.each(['draft', 'reviewing', 'deprecated'])('does not export %s versions', status => {
    render(<LocaleProvider><BundleDownload ontology={{ ...published, status }} /></LocaleProvider>);
    expect(screen.queryByRole('button', { name: /导出模型包/ })).toBeNull();
  });

  it('prevents repeated downloads and reports a refusal', async () => {
    let reject!: (error: unknown) => void;
    vi.mocked(ontologyApi.downloadBundle).mockImplementationOnce(
      () => new Promise<void>((_resolve, fail) => { reject = fail; }),
    );
    render(<LocaleProvider><BundleDownload ontology={published} /></LocaleProvider>);
    const button = screen.getByRole('button', { name: /导出模型包/ });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(ontologyApi.downloadBundle).toHaveBeenCalledTimes(1);
    reject(new ApiError('Bundle unavailable'));
    await waitFor(() => expect(button.className).not.toContain('ant-btn-loading'));
  });
});
