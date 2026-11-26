// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

import { LocaleProvider } from '../../i18n/locale';
import AnalyticsPage from './Analytics';

const RESULT = {
  requiresClarification: false,
  question: '合同总数',
  plan: {
    source: 'metric',
    metricCode: 'ContractCount',
    metricName: '合同总数',
    objectCode: 'contract',
    objectName: '合同',
    aggregation: 'count',
    measureAttributeCode: '',
    dimensions: [],
    filterExpression: '',
    permissionFilterExpression: '',
    sql: 'select count(*) as "value" from "contract" limit 200',
    parameters: [],
    dialect: 'sqlite',
    limit: 200,
    confidence: 'high',
    warnings: [],
    unit: '',
    explanation: ['对象: 合同 (contract)', '来源表: contract'],
  },
  chart: {
    type: 'kpi',
    title: '合同总数',
    x: '',
    y: 'value',
    series: '',
    unit: '',
    rows: [{ value: 3 }],
  },
  suggestions: [],
  error: '',
  rows: [{ value: 3 }],
  rowCount: 1,
  truncated: false,
};

vi.mock('../../api', async () => {
  const actual = await vi.importActual<typeof import('../../api')>('../../api');
  return {
    ...actual,
    ontologyApi: {
      list: vi.fn(async () => [{
        id: 1, name: '合同管理本体', domain: '合同', version: '0.1.0', status: 'draft', objectCount: 1,
      }]),
      listMetrics: vi.fn(async () => ({
        items: [{
          id: 1, ontologyId: 1, code: 'ContractCount', name: '合同总数', description: '',
          objectCode: 'contract', aggregation: 'count', measureAttributeCode: '', dimensions: [],
          filterExpression: '', formula: 'COUNT(*)', status: 'certified', certificationNote: '',
          certifiedBy: 'reviewer', certifiedAt: '', createdBy: 'admin', createdAt: '', updatedAt: '',
        }],
        objects: [], aggregations: ['count'], statuses: ['draft', 'certified', 'deprecated'],
      })),
      listAnalyticsBookmarks: vi.fn(async () => []),
      queryAnalytics: vi.fn(async () => RESULT),
      planAnalytics: vi.fn(async () => ({ ...RESULT, rows: undefined, rowCount: undefined, chart: { ...RESULT.chart, rows: [] } })),
      saveAnalyticsBookmark: vi.fn(async () => ({ id: 1, name: '合同总数看板' })),
      deleteAnalyticsBookmark: vi.fn(async () => ({ deleted: true })),
      runAnalyticsBookmark: vi.fn(async () => RESULT),
    },
  };
});

const mount = () => render(
  <LocaleProvider>
    <MemoryRouter initialEntries={['/analytics']}>
      <Routes>
        <Route path="/analytics" element={<AnalyticsPage />} />
      </Routes>
    </MemoryRouter>
  </LocaleProvider>,
);

afterEach(cleanup);

describe('AnalyticsPage', () => {
  it('asks a question, shows the SQL plan and renders the KPI result', async () => {
    const { ontologyApi } = await import('../../api');
    mount();
    const question = await screen.findByPlaceholderText('例如：有效合同金额是多少？');
    fireEvent.change(question, { target: { value: '合同总数' } });
    fireEvent.click(screen.getByRole('button', { name: /问\s*数/ }));
    await waitFor(() => expect(vi.mocked(ontologyApi.queryAnalytics)).toHaveBeenCalled());
    expect(await screen.findByText('select count(*) as "value" from "contract" limit 200')).toBeTruthy();
    expect((await screen.findAllByText('3')).length).toBeGreaterThan(0);
  });

  it('saves the current plan as a bookmark', async () => {
    const { ontologyApi } = await import('../../api');
    mount();
    const question = await screen.findByPlaceholderText('例如：有效合同金额是多少？');
    fireEvent.change(question, { target: { value: '合同总数' } });
    fireEvent.click(screen.getByRole('button', { name: /问\s*数/ }));
    await screen.findByText('select count(*) as "value" from "contract" limit 200');
    fireEvent.click(screen.getByRole('button', { name: /收藏为看板/ }));
    const name = await screen.findByPlaceholderText('例如：有效合同金额');
    fireEvent.change(name, { target: { value: '合同总数看板' } });
    const dialog = screen.getByRole('dialog');
    fireEvent.click(dialog.querySelector('.ant-btn-primary') as HTMLElement);
    await waitFor(() => expect(vi.mocked(ontologyApi.saveAnalyticsBookmark)).toHaveBeenCalledWith(
      1,
      expect.objectContaining({ name: '合同总数看板', question: '合同总数', metricCode: 'ContractCount' }),
    ));
  });
});
