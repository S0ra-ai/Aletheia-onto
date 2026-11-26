// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { ApiError, ontologyApi } from '../../api';
import { AuthContext } from '../../auth/context';
import { CAPABILITIES } from '../../auth/session';
import { LocaleProvider } from '../../i18n/locale';
import type { MappingReviewResult, Ontology, SemanticMapping } from '../../types';
import MappingList from './MappingList';
import OntologyDetail from '../ontology/OntologyDetail';

vi.mock('../../api', async () => {
  const actual = await vi.importActual<typeof import('../../api')>('../../api');
  return {
    ...actual,
    ontologyApi: {
      ...actual.ontologyApi, list: vi.fn(), getMappings: vi.fn(), reviewMappings: vi.fn(),
      get: vi.fn(), getReleaseReadiness: vi.fn(),
      compare: vi.fn().mockResolvedValue({
        base: { id: 1, name: 'Orders', version: '1' },
        target: { id: 2, name: 'Orders', version: '2' },
        summary: {
          declarations: { added: 0, removed: 0, modified: 0, unchanged: 0 },
          reviews: { added: 0, removed: 0, modified: 0, unchanged: 0 },
        },
        reviews: false, permissionsIncluded: false, kinds: [], items: [],
        pagination: { total: 0, limit: 20, offset: 0, hasMore: false },
      }),
    },
  };
});

const draft = { id: 2, name: 'Orders', domain: 'sales', version: '2', status: 'draft' } as Ontology;
const other = { ...draft, id: 3, name: 'Other orders', version: '3' };
const frozen = { ...draft, id: 1, version: '1', status: 'published' };
const row = (id: number, status = 'pending') => ({
  id, mappingType: 'column_to_attribute', sourceRef: `orders.field_${id}`, targetRef: `order.field${id}`,
  sourceTable: `table_${id}`, sourceColumn: `field_${id}`, targetObjectCode: 'order',
  targetAttributeCode: `field${id}`, confidence: 0.9, status,
  reviewer: status === 'pending' ? '' : 'expert', reviewedAt: status === 'pending' ? null : '2026-10-30 09:00:00',
  evidence: `Schema evidence ${id}`,
}) as SemanticMapping;
const rows = [row(11), row(12), row(13, 'confirmed')];
function page(items = rows, total = items.length) {
  return { items, pagination: { total, limit: 50, offset: 0, hasMore: total > 50 } };
}
type MappingPage = Awaited<ReturnType<typeof ontologyApi.getMappings>>;

beforeEach(() => {
  window.history.replaceState({}, '', '/');
  vi.mocked(ontologyApi.list).mockReset().mockResolvedValue([frozen, draft, other]);
  vi.mocked(ontologyApi.getMappings).mockReset().mockResolvedValue(page());
  vi.mocked(ontologyApi.reviewMappings).mockReset().mockResolvedValue({
    ontologyId: 2, status: 'confirmed', reviewedCount: 1,
  });
  vi.mocked(ontologyApi.get).mockReset().mockResolvedValue({
    ontology: draft, objects: [], attributes: [], relations: [], mappings: [], rules: [],
  });
  vi.mocked(ontologyApi.getReleaseReadiness).mockReset().mockResolvedValue({
    ontologyId: draft.id, name: draft.name, version: draft.version,
    status: 'ready', summary: {
      passedGates: 1, totalGates: 1, objects: 0, dataSources: 0,
      blockers: 0, warnings: 0, confirmedMappings: 0, pendingMappings: 0, rejectedMappings: 0, publishedRules: 0,
    }, gates: [], dataSources: [], nextActions: [],
  });
});
afterEach(cleanup);

function Navigation() {
  const location = useLocation();
  const navigate = useNavigate();
  return <>
    <output data-testid="location">{location.pathname}{location.search}</output>
    <button onClick={() => navigate('/mapping?ontology=3&status=pending')}>Other ontology</button>
    <button onClick={() => navigate('/mapping?ontology=2&status=confirmed')}>Confirmed filter</button>
  </>;
}

function mount(
  query = '?ontology=2&status=pending',
  capability: string | null = CAPABILITIES.review,
  detail = false,
) {
  return render(<MemoryRouter initialEntries={[detail ? '/ontology/2?tab=compare&base=1' : `/mapping${query}`]}>
    <LocaleProvider><AuthContext.Provider value={{
      user: null, initializing: false, signIn: vi.fn(), signOut: vi.fn(),
      can: needed => needed === capability,
    }}>
      {detail ? <Routes><Route path="/ontology/:id" element={<OntologyDetail />} /></Routes> : <MappingList />}
      <Navigation />
    </AuthContext.Provider></LocaleProvider>
  </MemoryRouter>);
}

async function loaded() {
  return screen.findByRole('checkbox', { name: '选择映射 11' });
}
async function select(name: string, option: string) {
  fireEvent.mouseDown(screen.getByRole('combobox', { name }));
  fireEvent.click(await screen.findByText(option, { selector: '.ant-select-item-option-content' }));
}
const submit = () => fireEvent.click(screen.getByRole('button', { name: /提交审核结论/ }));
const reviewRow = (id = 11) => fireEvent.click(within(
  screen.getByText(`table_${id}`).closest('tr')!,
).getByRole('button', { name: /审\s*核/ }));

describe('mapping review', () => {
  it('opens a shared ontology and status URL and expands evidence and review provenance', async () => {
    mount();
    await loaded();
    expect(ontologyApi.getMappings).toHaveBeenCalledWith(2, { status: 'pending', limit: 50, offset: 0 });
    fireEvent.click(document.querySelector('.ant-table-row-expand-icon')!);
    expect(await screen.findByText('orders.field_11')).toBeTruthy();
    expect(screen.getByText('order.field11')).toBeTruthy();
    expect(screen.getByText('Schema evidence 11')).toBeTruthy();
    expect(screen.getByText('尚未审核')).toBeTruthy();
    fireEvent.click(document.querySelectorAll('.ant-table-row-expand-icon')[2]);
    expect(await screen.findByText('2026-10-30 09:00:00')).toBeTruthy();
  });

  it('reviews one pending row with the entered note and leaves the other rows outside its scope', async () => {
    mount();
    await loaded();
    reviewRow();
    expect(await screen.findByText('仅审核所选 1 条待审映射')).toBeTruthy();
    expect(screen.getByText('Orders v2；结论与意见会记录在审核留痕中。')).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox', { name: '审核意见（可选）' }), {
      target: { value: 'Checked against the source schema' },
    });
    submit();
    await waitFor(() => expect(ontologyApi.reviewMappings).toHaveBeenCalledExactlyOnceWith(2, {
      status: 'confirmed', note: 'Checked against the source schema', mappingIds: [11],
    }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(ontologyApi.getMappings).toHaveBeenCalledTimes(2);
  });

  it('only selects pending rows and submits the chosen IDs with a rejection', async () => {
    mount();
    fireEvent.click(await loaded());
    fireEvent.click(screen.getByRole('checkbox', { name: '选择映射 12' }));
    expect(screen.queryByRole('checkbox', { name: '选择映射 13' })).toBeNull();
    expect(within(screen.getByText('table_13').closest('tr')!).getByRole('button', { name: /审\s*核/ }))
      .toHaveProperty('disabled', true);
    fireEvent.click(screen.getByRole('button', { name: '审核所选 2 条' }));
    await select('审核结论', '已驳回');
    submit();
    await waitFor(() => expect(ontologyApi.reviewMappings).toHaveBeenCalledExactlyOnceWith(2, {
      status: 'rejected', note: '', mappingIds: [11, 12],
    }));
    await waitFor(() => expect(screen.getByRole('button', { name: '审核所选 0 条' })).toHaveProperty('disabled', true));
  });

  it.each([
    ['确认全部待审', 'confirmed'],
    ['拒绝全部待审', 'rejected'],
  ])('requires an explicit whole-ontology confirmation for %s', async (button, status) => {
    mount('?ontology=2&status=confirmed');
    await loaded();
    fireEvent.click(screen.getByRole('button', { name: button }));
    expect(await screen.findByText('审核此本体的全部待审映射，包括其他页，不受当前筛选限制。')).toBeTruthy();
    expect(ontologyApi.reviewMappings).not.toHaveBeenCalled();
    submit();
    await waitFor(() => expect(ontologyApi.reviewMappings).toHaveBeenCalledExactlyOnceWith(2, { status, note: '' }));
  });

  it('cancels the confirmation without sending a review', async () => {
    mount();
    await loaded();
    reviewRow();
    fireEvent.click(await screen.findByRole('button', { name: /取\s*消/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(ontologyApi.reviewMappings).not.toHaveBeenCalled();
  });

  it.each([null, CAPABILITIES.read, CAPABILITIES.write, CAPABILITIES.publish])(
    'leaves mappings viewable without review capability (%s)', async capability => {
      mount('?ontology=2', capability);
      await screen.findByText('table_11');
      expect(screen.queryByRole('checkbox')).toBeNull();
      expect(screen.queryByRole('button', { name: /^审\s*核$/ })).toBeNull();
      expect(screen.getByRole('button', { name: '确认全部待审' })).toHaveProperty('disabled', true);
      expect(ontologyApi.reviewMappings).not.toHaveBeenCalled();
    },
  );

  it.each(['published', 'deprecated'])('keeps %s definitions read-only', async status => {
    vi.mocked(ontologyApi.list).mockResolvedValue([{ ...draft, status }]);
    mount();
    await screen.findByText('table_11');
    expect(await screen.findByText('模型定义已冻结，映射仅供查看。需要调整时请派生新版本。')).toBeTruthy();
    expect(screen.queryByRole('checkbox')).toBeNull();
    expect(screen.getByRole('button', { name: '确认全部待审' })).toHaveProperty('disabled', true);
  });

  it('preserves the decision and note after refusal and allows retry', async () => {
    vi.mocked(ontologyApi.reviewMappings).mockRejectedValueOnce(new ApiError('Review conflict'));
    mount();
    await loaded();
    reviewRow();
    const note = screen.getByRole('textbox', { name: '审核意见（可选）' });
    fireEvent.change(note, { target: { value: 'Keep this note' } });
    await select('审核结论', '已驳回');
    submit();
    expect(await screen.findByText('Review conflict')).toBeTruthy();
    expect(note).toHaveProperty('value', 'Keep this note');
    submit();
    await waitFor(() => expect(ontologyApi.reviewMappings).toHaveBeenLastCalledWith(2, {
      status: 'rejected', note: 'Keep this note', mappingIds: [11],
    }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('offers a fresh selection after a stale review is refused', async () => {
    vi.mocked(ontologyApi.reviewMappings).mockRejectedValueOnce(new ApiError('Already reviewed'));
    mount();
    await loaded();
    reviewRow();
    submit();
    await screen.findByText('Already reviewed');
    vi.mocked(ontologyApi.getMappings).mockResolvedValue(page([row(11, 'rejected'), row(12)]));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /刷\s*新/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await screen.findByRole('checkbox', { name: '选择映射 12' });
    expect(screen.queryByRole('checkbox', { name: '选择映射 11' })).toBeNull();
  });

  it('prevents repeated submissions and locks scope and inputs while saving', async () => {
    let resolve!: (result: MappingReviewResult) => void;
    vi.mocked(ontologyApi.reviewMappings).mockImplementationOnce(() => new Promise(done => { resolve = done; }));
    mount();
    await loaded();
    reviewRow();
    submit();
    submit();
    expect(ontologyApi.reviewMappings).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('textbox', { name: '审核意见（可选）' })).toHaveProperty('disabled', true);
    expect(screen.getByRole('button', { name: /取\s*消/ })).toHaveProperty('disabled', true);
    expect(screen.getByRole('combobox', { name: '选择本体：' })).toHaveProperty('disabled', true);
    await act(async () => { resolve({ ontologyId: 2, status: 'confirmed', reviewedCount: 1 }); });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('stores filter and ontology changes in the URL and clears the selection', async () => {
    mount();
    fireEvent.click(await loaded());
    await select('筛选审核状态', '已确认');
    await waitFor(() => expect(ontologyApi.getMappings).toHaveBeenLastCalledWith(2, {
      status: 'confirmed', limit: 50, offset: 0,
    }));
    expect(screen.getByTestId('location').textContent).toBe('/mapping?ontology=2&status=confirmed');
    expect(screen.getByRole('button', { name: '审核所选 0 条' })).toHaveProperty('disabled', true);
    fireEvent.click(await loaded());
    await select('选择本体：', 'Other orders v3（草案）');
    await waitFor(() => expect(ontologyApi.getMappings).toHaveBeenLastCalledWith(3, {
      status: 'confirmed', limit: 50, offset: 0,
    }));
    expect(screen.getByTestId('location').textContent).toBe('/mapping?ontology=3&status=confirmed');
    expect(screen.getByRole('button', { name: '审核所选 0 条' })).toHaveProperty('disabled', true);
  });

  it.each(['Other ontology', 'Confirmed filter'])('ignores a late response after %s navigation', async button => {
    let resolveOld!: (value: MappingPage) => void;
    vi.mocked(ontologyApi.getMappings).mockImplementationOnce(() => new Promise(done => { resolveOld = done; }));
    mount();
    await waitFor(() => expect(ontologyApi.getMappings).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole('button', { name: button }));
    await loaded();
    await act(async () => { resolveOld(page([row(99)])); });
    expect(screen.queryByText('table_99')).toBeNull();
    expect(screen.getByText('table_11')).toBeTruthy();
  });

  it('uses server paging, clears the page selection and resets paging on a filter change', async () => {
    vi.mocked(ontologyApi.getMappings).mockResolvedValue(page(rows, 101));
    mount();
    fireEvent.click(await loaded());
    fireEvent.click(screen.getByTitle('2'));
    await waitFor(() => expect(ontologyApi.getMappings).toHaveBeenLastCalledWith(2, {
      status: 'pending', limit: 50, offset: 50,
    }));
    expect(screen.getByRole('button', { name: '审核所选 0 条' })).toHaveProperty('disabled', true);
    await select('筛选审核状态', '已确认');
    await waitFor(() => expect(ontologyApi.getMappings).toHaveBeenLastCalledWith(2, {
      status: 'confirmed', limit: 50, offset: 0,
    }));
  });

  it('returns to the last existing page when review empties the final filtered page', async () => {
    vi.mocked(ontologyApi.getMappings).mockResolvedValueOnce(page(rows, 51))
      .mockResolvedValueOnce(page([row(99)], 51))
      .mockResolvedValueOnce(page([], 50))
      .mockResolvedValue(page(rows, 50));
    mount();
    await loaded();
    fireEvent.click(screen.getByTitle('2'));
    await screen.findByRole('checkbox', { name: '选择映射 99' });
    reviewRow(99);
    submit();
    await loaded();
    expect(ontologyApi.getMappings).toHaveBeenLastCalledWith(2, { status: 'pending', limit: 50, offset: 0 });
    expect(screen.queryByText('table_99')).toBeNull();
  });

  it('retries mapping read failures without describing them as an empty queue', async () => {
    vi.mocked(ontologyApi.getMappings).mockRejectedValueOnce(new ApiError('Queue unavailable'));
    mount();
    await screen.findByText('Queue unavailable');
    expect(screen.queryByText('此状态下没有映射')).toBeNull();
    expect(screen.getByRole('button', { name: '确认全部待审' })).toHaveProperty('disabled', true);
    fireEvent.click(screen.getByRole('button', { name: /重\s*试/ }));
    await loaded();
    expect(screen.queryByText('Queue unavailable')).toBeNull();
  });

  it('retries the ontology list independently before allowing review', async () => {
    vi.mocked(ontologyApi.list).mockRejectedValueOnce(new ApiError('Ontology list unavailable'));
    mount();
    await screen.findByText('Ontology list unavailable');
    expect(screen.queryByRole('checkbox')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /重\s*试/ }));
    await loaded();
    expect(ontologyApi.list).toHaveBeenCalledTimes(2);
  });

  it('offers an English confirmation and evidence flow', async () => {
    window.history.replaceState({}, '', '/?lang=en');
    mount();
    await screen.findByRole('checkbox', { name: 'Select mapping 11' });
    fireEvent.click(screen.getByRole('button', { name: 'Confirm all pending' }));
    expect(await screen.findByText(/Review every pending mapping of this ontology, including other pages/)).toBeTruthy();
    expect(screen.getByRole('textbox', { name: 'Review note (optional)' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Submit review' })).toBeTruthy();
  });
});

describe('mapping review entry from ontology detail', () => {
  it('links the current editable version directly to its pending queue', async () => {
    // The header remains available when a derived version opens on the comparison tab.
    mount('', CAPABILITIES.review, true);
    fireEvent.click(await screen.findByRole('button', { name: '审核此版本的映射' }));
    expect(screen.getByTestId('location').textContent).toBe('/mapping?ontology=2&status=pending');
  });

  it.each([CAPABILITIES.read, CAPABILITIES.write, CAPABILITIES.publish])(
    'hides the review shortcut without the review capability (%s)', async capability => {
      mount('', capability, true);
      await screen.findByText('本体详情');
      expect(screen.queryByRole('button', { name: '审核此版本的映射' })).toBeNull();
    },
  );

  it.each(['published', 'deprecated'])('hides the review shortcut on %s versions', async status => {
    vi.mocked(ontologyApi.get).mockResolvedValue({
      ontology: { ...draft, status }, objects: [], attributes: [], relations: [], mappings: [], rules: [],
    });
    mount('', CAPABILITIES.review, true);
    await screen.findByText('本体详情');
    expect(screen.queryByRole('button', { name: '审核此版本的映射' })).toBeNull();
  });
});
