// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { ApiError, ontologyApi } from '../../api';
import { LocaleProvider } from '../../i18n/locale';
import type { ModelComparisonResult, Ontology } from '../../types';
import ModelComparison from './ModelComparison';

vi.mock('../../api', async () => {
  const actual = await vi.importActual<typeof import('../../api')>('../../api');
  return {
    ...actual,
    ontologyApi: { ...actual.ontologyApi, list: vi.fn(), compare: vi.fn() },
  };
});

const current = { id: 2, name: 'Orders', domain: 'sales', version: '2', status: 'draft' } as Ontology;
const baseline = { ...current, id: 1, version: '1', status: 'published' } as Ontology;
const third = { ...baseline, id: 3, version: '0' };
const result: ModelComparisonResult = {
  base: baseline,
  target: current,
  summary: {
    declarations: { added: 0, removed: 0, modified: 1, unchanged: 20 },
    reviews: { added: 0, removed: 0, modified: 1, unchanged: 3 },
  },
  reviews: false, permissionsIncluded: false, kinds: ['rules', 'mappings'],
  items: [{
    id: 'rule:positive', kind: 'rules', identity: ['positive'], change: 'modified',
    fields: ['expression'], before: { expression: 'amount > 0' }, after: { expression: 'amount > 100' },
  }],
  pagination: { limit: 20, offset: 0, total: 1, hasMore: false },
};

beforeEach(() => {
  window.history.replaceState({}, '', '/');
  vi.mocked(ontologyApi.list).mockReset().mockResolvedValue([baseline, current, third]);
  vi.mocked(ontologyApi.compare).mockReset().mockResolvedValue(result);
});

afterEach(cleanup);

function Location() {
  return <output data-testid="location">{useLocation().search}</output>;
}

function mount(query = '?base=1') {
  return render(<MemoryRouter initialEntries={[`/ontology/2${query}`]}>
    <LocaleProvider><ModelComparison ontology={current} /><Location /></LocaleProvider>
  </MemoryRouter>);
}

describe('version comparison', () => {
  it('opens a shared baseline link and shows direction, summary and changed values', async () => {
    mount();
    await screen.findByText('positive');
    expect(ontologyApi.compare).toHaveBeenCalledWith(2, 1, { reviews: false, limit: 20, offset: 0 });
    expect(screen.getByText('Orders v1 → Orders v2')).toBeTruthy();
    expect(screen.getByText('新增 0 · 删除 0 · 修改 1 · 未变化 20')).toBeTruthy();
    expect(screen.getByText('expression')).toBeTruthy();
    fireEvent.click(document.querySelector('.ant-table-row-expand-icon')!);
    expect(await screen.findByText('amount > 0')).toBeTruthy();
    expect(screen.getByText('amount > 100')).toBeTruthy();
    expect(screen.getByText('权限策略的差异仅向管理员展示。')).toBeTruthy();
  });

  it('waits for an explicit baseline and puts the chosen version in the URL', async () => {
    mount('');
    expect(await screen.findByText('请选择基准版本，查看当前版本的变化')).toBeTruthy();
    expect(ontologyApi.compare).not.toHaveBeenCalled();
    await waitFor(() => expect(ontologyApi.list).toHaveBeenCalled());
    fireEvent.mouseDown(screen.getByRole('combobox', { name: '选择对比基准版本' }));
    fireEvent.click(await screen.findByText('Orders v1', { selector: '.ant-select-item-option-content' }));
    await waitFor(() => expect(ontologyApi.compare).toHaveBeenCalledWith(2, 1, { reviews: false, limit: 20, offset: 0 }));
    expect(screen.getByTestId('location').textContent).toContain('base=1');
  });

  it('loads review changes separately from model declarations', async () => {
    mount();
    await screen.findByText('positive');
    vi.mocked(ontologyApi.compare).mockResolvedValue({
      ...result, reviews: true, items: [{
        id: 'mapping:amount', kind: 'mappings', identity: ['amount'], change: 'modified', fields: ['status'],
        before: { status: 'confirmed' }, after: { status: 'pending' },
      }],
    });
    fireEvent.mouseDown(screen.getByRole('combobox', { name: '比较范围' }));
    fireEvent.click(await screen.findByText('审核状态', { selector: '.ant-select-item-option-content' }));
    await screen.findByText('amount');
    expect(ontologyApi.compare).toHaveBeenLastCalledWith(2, 1, { reviews: true, limit: 20, offset: 0 });
    expect(screen.queryByText('positive')).toBeNull();
    fireEvent.click(document.querySelector('.ant-table-row-expand-icon')!);
    expect(await screen.findByText('已确认')).toBeTruthy();
    expect(screen.getByText('待审核')).toBeTruthy();
  });

  it('uses the server total to request the next page', async () => {
    vi.mocked(ontologyApi.compare).mockResolvedValue({
      ...result, pagination: { limit: 20, offset: 0, total: 41, hasMore: true },
    });
    mount();
    await screen.findByText('positive');
    fireEvent.click(screen.getByTitle('2'));
    await waitFor(() => expect(ontologyApi.compare).toHaveBeenLastCalledWith(2, 1, {
      reviews: false, limit: 20, offset: 20,
    }));
  });

  it('shows a failed comparison as an error and retries it', async () => {
    vi.mocked(ontologyApi.compare).mockRejectedValueOnce(new ApiError('Read unavailable'));
    mount();
    await screen.findByText('Read unavailable');
    expect(screen.queryByText('此范围内没有差异')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /重\s*试/ }));
    await screen.findByText('positive');
    expect(screen.queryByText('Read unavailable')).toBeNull();
  });

  it('allows the version list to be retried independently', async () => {
    vi.mocked(ontologyApi.list).mockRejectedValueOnce(new ApiError('Version list unavailable'));
    mount('');
    await screen.findByText('Version list unavailable');
    fireEvent.click(screen.getByRole('button', { name: /重\s*试/ }));
    await waitFor(() => expect(screen.queryByText('Version list unavailable')).toBeNull());
    expect(ontologyApi.list).toHaveBeenCalledTimes(2);
  });

  it('ignores a late response after the baseline changes', async () => {
    let resolveOld!: (value: ModelComparisonResult) => void;
    vi.mocked(ontologyApi.compare).mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
    mount();
    await waitFor(() => expect(ontologyApi.compare).toHaveBeenCalled());
    fireEvent.mouseDown(screen.getByRole('combobox', { name: '选择对比基准版本' }));
    fireEvent.click(await screen.findByText('Orders v0', { selector: '.ant-select-item-option-content' }));
    await screen.findByText('positive');
    await act(async () => {
      resolveOld({ ...result, items: [{ ...result.items[0], id: 'old', identity: ['stale_response'] }] });
    });
    await waitFor(() => expect(ontologyApi.compare).toHaveBeenCalledTimes(2));
    expect(screen.queryByText('stale_response')).toBeNull();
    expect(screen.getByText('positive')).toBeTruthy();
  });

  it('renders comparison labels in English too', async () => {
    window.history.replaceState({}, '', '/?lang=en');
    mount();
    await screen.findByText('positive');
    expect(screen.getByText('Business rules')).toBeTruthy();
    expect(screen.getByText('Modified')).toBeTruthy();
    expect(screen.getByText('Added 0 · Removed 0 · Modified 1 · Unchanged 20')).toBeTruthy();
    expect(screen.getByText('Permission-policy differences are visible only to administrators.')).toBeTruthy();
  });
});
