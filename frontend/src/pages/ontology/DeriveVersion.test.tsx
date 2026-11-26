// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { ApiError, ontologyApi } from '../../api';
import { AuthContext } from '../../auth/context';
import { CAPABILITIES } from '../../auth/session';
import { LocaleProvider } from '../../i18n/locale';
import type { Ontology, OntologyDerivation } from '../../types';
import DeriveVersion from './DeriveVersion';
import OntologyList from './OntologyList';
import OntologyDetail from './OntologyDetail';

vi.mock('../../api', async () => {
  const actual = await vi.importActual<typeof import('../../api')>('../../api');
  return {
    ...actual,
    ontologyApi: {
      ...actual.ontologyApi, derive: vi.fn(), list: vi.fn(), downloadTypescript: vi.fn(),
      get: vi.fn().mockResolvedValue({
        ontology: { id: 1, name: 'Orders', version: '1.0.0', status: 'published', domain: 'sales' },
        objects: [], attributes: [], relations: [], mappings: [], rules: [],
      }),
      getReleaseReadiness: vi.fn().mockResolvedValue({
        status: 'ready', summary: {
          passedGates: 1, totalGates: 1, objects: 0, dataSources: 0,
          blockers: 0, warnings: 0, confirmedMappings: 0, pendingMappings: 0, publishedRules: 0,
        }, gates: [], dataSources: [], nextActions: [],
      }),
    },
    dataSourceApi: { ...actual.dataSourceApi, list: vi.fn().mockResolvedValue([]) },
    industryBlueprintApi: { ...actual.industryBlueprintApi, list: vi.fn().mockResolvedValue([]) },
  };
});

const source = { id: 1, name: 'Orders', domain: 'sales', version: '1.0.0', status: 'published' } as Ontology;
const derived: OntologyDerivation = {
  id: 2, name: 'Orders', domain: 'sales', version: '2.0.0', status: 'draft',
  sourceOntologyId: 1, objectCount: 2, mappingCount: 8, ruleCount: 3,
  copiedCounts: { objects: 2, mappings: 8, rules: 3 },
};

beforeEach(() => {
  window.history.replaceState({}, '', '/');
  vi.mocked(ontologyApi.derive).mockReset().mockResolvedValue(derived);
  vi.mocked(ontologyApi.list).mockReset().mockResolvedValue([source, {
    ...source, id: 2, name: 'Draft orders', version: '2.0.0', status: 'draft',
  }]);
});
afterEach(cleanup);

function Location() {
  const location = useLocation();
  return <output data-testid="location">{location.pathname}{location.search}</output>;
}

function mount(
  capability: string | null = CAPABILITIES.publish,
  ontology = source,
  page: 'derive' | 'list' | 'detail' = 'derive',
) {
  return render(<MemoryRouter initialEntries={['/ontology/1']}>
    <LocaleProvider>
      <AuthContext.Provider value={{
        user: null, initializing: false, signIn: vi.fn(), signOut: vi.fn(),
        can: needed => needed === capability,
      }}>
        {page === 'list' ? <OntologyList /> : page === 'detail'
          ? <Routes><Route path="/ontology/:id" element={<OntologyDetail />} /></Routes>
          : <DeriveVersion ontology={ontology} />}
        <Location />
      </AuthContext.Provider>
    </LocaleProvider>
  </MemoryRouter>);
}

async function open() {
  fireEvent.click(screen.getByRole('button', { name: '派生新版本' }));
  return screen.findByRole('textbox', { name: '新版本号' });
}

const submit = () => fireEvent.click(screen.getByRole('button', { name: /创建草案并查看差异/ }));

describe('derive a version from the console', () => {
  it('is reachable from a published ontology detail page', async () => {
    mount(CAPABILITIES.publish, source, 'detail');
    expect(await screen.findByRole('button', { name: '派生新版本' })).toBeTruthy();
    await open();
    expect(screen.getByText('来源：Orders v1.0.0')).toBeTruthy();
  });

  it('offers the published version projection from the same detail header', async () => {
    mount(CAPABILITIES.read, source, 'detail');
    fireEvent.click(await screen.findByRole('button', { name: /下载 TypeScript/ }));
    expect(await screen.findByText('生成来源：Orders v1.0.0')).toBeTruthy();
    expect(screen.getByText(/不含凭据或实例数据/)).toBeTruthy();
  });

  it('explains re-review, creates a named draft and opens its comparison with the source', async () => {
    mount();
    const input = await open();
    expect(screen.getByText('来源：Orders v1.0.0')).toBeTruthy();
    expect(screen.getByText(/语义映射将重新待审/)).toBeTruthy();
    fireEvent.change(input, { target: { value: '  2.0.0  ' } });
    submit();
    await waitFor(() => expect(ontologyApi.derive).toHaveBeenCalledExactlyOnceWith(1, '2.0.0'));
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/ontology/2?tab=compare&base=1'));
    expect(screen.queryByRole('textbox')).toBeNull();
  });

  it.each([null, CAPABILITIES.read, CAPABILITIES.write, CAPABILITIES.review])(
    'does not offer derivation without publish capability (%s)', capability => {
      mount(capability);
      expect(screen.queryByRole('button')).toBeNull();
      expect(ontologyApi.derive).not.toHaveBeenCalled();
    },
  );

  it.each(['draft', 'reviewing', 'deprecated'])('does not offer derivation from %s', status => {
    mount(CAPABILITIES.publish, { ...source, status });
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('validates blank and unchanged labels before sending a request', async () => {
    mount();
    const input = await open();
    fireEvent.change(input, { target: { value: '   ' } });
    submit();
    expect(await screen.findByText('版本号须为 1 至 50 个字符，且不能包含控制字符。')).toBeTruthy();
    fireEvent.change(input, { target: { value: '  1.0.0  ' } });
    submit();
    expect(await screen.findByText('请填写与来源版本不同的新版本号。')).toBeTruthy();
    expect(ontologyApi.derive).not.toHaveBeenCalled();
  });

  it('retains the label on server refusal and lets the user correct it', async () => {
    vi.mocked(ontologyApi.derive).mockRejectedValueOnce(new ApiError('Version already exists'));
    mount();
    const input = await open();
    fireEvent.change(input, { target: { value: 'existing' } });
    submit();
    await screen.findByText('Version already exists');
    expect(input).toHaveProperty('value', 'existing');
    expect(screen.getByTestId('location').textContent).toBe('/ontology/1');
    fireEvent.change(input, { target: { value: '2.0.0' } });
    submit();
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/ontology/2?tab=compare&base=1'));
    expect(ontologyApi.derive).toHaveBeenCalledTimes(2);
  });

  it('prevents repeated submissions while the draft is being created', async () => {
    let resolve!: (result: OntologyDerivation) => void;
    vi.mocked(ontologyApi.derive).mockImplementationOnce(() => new Promise(done => { resolve = done; }));
    mount();
    const input = await open();
    fireEvent.change(input, { target: { value: '2.0.0' } });
    submit();
    fireEvent.keyDown(input, { key: 'Enter', code: 'Enter', charCode: 13 });
    submit();
    expect(ontologyApi.derive).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: /取\s*消/ })).toHaveProperty('disabled', true);
    await act(async () => { resolve(derived); });
    expect(screen.getByTestId('location').textContent).toBe('/ontology/2?tab=compare&base=1');
  });

  it('cancels without creating a draft', async () => {
    mount();
    await open();
    fireEvent.click(screen.getByRole('button', { name: /取\s*消/ }));
    await waitFor(() => expect(screen.queryByRole('textbox')).toBeNull());
    expect(ontologyApi.derive).not.toHaveBeenCalled();
  });

  it('offers the flow in English', async () => {
    window.history.replaceState({}, '', '/?lang=en');
    mount();
    fireEvent.click(screen.getByRole('button', { name: 'Derive a new version' }));
    expect(await screen.findByRole('textbox', { name: 'New version label' })).toBeTruthy();
    expect(screen.getByText(/Semantic mappings require review again/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Create draft and compare' })).toBeTruthy();
  });
});

describe('model list editing', () => {
  it('opens the draft editor using an existing detail route', async () => {
    mount(CAPABILITIES.write, source, 'list');
    await screen.findByText('Draft orders');
    expect(screen.getAllByRole('button', { name: /编\s*辑/ })).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: /编\s*辑/ }));
    expect(screen.getByTestId('location').textContent).toBe('/ontology/2?tab=objects');
  });

  it('keeps versions viewable without offering editing to a reader', async () => {
    mount(CAPABILITIES.read, source, 'list');
    await screen.findByText('Draft orders');
    expect(screen.queryByRole('button', { name: /编\s*辑/ })).toBeNull();
    expect(screen.getAllByRole('button', { name: /查\s*看/ })).toHaveLength(2);
  });
});
