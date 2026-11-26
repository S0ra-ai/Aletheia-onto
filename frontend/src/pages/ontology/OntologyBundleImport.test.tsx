// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ApiError, ontologyApi } from '../../api';
import { LocaleProvider } from '../../i18n/locale';
import type { DataSource, OntologyBundleImportResult } from '../../types';
import OntologyBundleImport from './OntologyBundleImport';
import { parseOntologyBundle } from './ontologyBundle';

vi.mock('../../api', async () => {
  const actual = await vi.importActual<typeof import('../../api')>('../../api');
  return { ...actual, ontologyApi: { ...actual.ontologyApi, importBundle: vi.fn() } };
});

const sources = [
  { id: 1, name: '合同生产库', sourceType: 'sqlite' },
  { id: 2, name: '合同目标库', sourceType: 'sqlite' },
  { id: 3, name: '另一个库', sourceType: 'csv' },
] as DataSource[];

const bundle = {
  format: 'aletheia.model-bundle',
  formatVersion: 1,
  scope: 'core-model',
  ontology: { name: '合同', domain: '合同管理', version: '1.0.0' },
  sources: [{
    key: 'source-1', name: '合同生产库', sourceType: 'sqlite', tables: ['contract', 'customer'],
  }],
  objects: [{ code: 'contract' }],
  counts: { sources: 1, objects: 4, attributes: 28, relations: 3, rules: 9, mappings: 33 },
};

const result: OntologyBundleImportResult = {
  ontologyId: 9,
  name: '合同',
  domain: '合同管理',
  version: '2.0.0',
  status: 'draft',
  counts: { sources: 1, objects: 4, attributes: 28, relations: 3, rules: 9, mappings: 33 },
  sourceBindings: { 'source-1': 1 },
  warnings: [],
};

beforeEach(() => {
  window.history.replaceState({}, '', '/');
  vi.mocked(ontologyApi.importBundle).mockReset().mockResolvedValue(result);
});
afterEach(cleanup);

function mount(dataSources = sources, onImported = vi.fn()) {
  render(<LocaleProvider><OntologyBundleImport dataSources={dataSources} onImported={onImported} /></LocaleProvider>);
  return onImported;
}

async function open() {
  fireEvent.click(screen.getByRole('button', { name: /导入模型包/ }));
  return screen.findByRole('dialog');
}

async function upload(value: unknown) {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  const file = new File([JSON.stringify(value)], 'contract.model.json', { type: 'application/json' });
  fireEvent.change(input, { target: { files: [file] } });
  await waitFor(() => expect(screen.getAllByText('contract.model.json')).toHaveLength(2));
}

describe('portable model bundle import', () => {
  it('parses counts and source coordinates before uploading', () => {
    const parsed = parseOntologyBundle(JSON.stringify(bundle));
    expect(parsed.name).toBe('合同');
    expect(parsed.sources[0]).toMatchObject({
      key: 'source-1', name: '合同生产库', tables: ['contract', 'customer'],
    });
  });

  it('accepts the version 2 full-model bundle while retaining version 1 compatibility', () => {
    const full = { ...bundle, formatVersion: 2, scope: 'full-model' };
    expect(parseOntologyBundle(JSON.stringify(full)).sources).toEqual(bundle.sources);
    expect(parseOntologyBundle(JSON.stringify(bundle)).name).toBe('合同');
    expect(() => parseOntologyBundle(JSON.stringify({
      ...bundle, formatVersion: 2, scope: 'core-model',
    }))).toThrow('format');
  });

  it.each([
    ['not json', 'root'],
    [JSON.stringify({ format: 'other' }), 'format'],
    [JSON.stringify({ ...bundle, ontology: null }), 'ontology'],
    [JSON.stringify({ ...bundle, sources: [{ key: '' }] }), 'sources'],
  ])('refuses a file the server could not use (%s)', (raw, code) => {
    expect(() => parseOntologyBundle(raw)).toThrow(code);
  });

  it('auto-binds a uniquely named source and imports into a new draft', async () => {
    const onImported = mount();
    await open();
    await upload(bundle);
    expect(screen.getByDisplayValue('合同')).toBeTruthy();
    expect(screen.getByDisplayValue('合同管理')).toBeTruthy();
    expect(screen.getByDisplayValue('1.0.0')).toBeTruthy();
    expect(screen.getByText('contract, customer')).toBeTruthy();
    expect(ontologyApi.importBundle).not.toHaveBeenCalled();

    fireEvent.change(screen.getByRole('textbox', { name: '新版本号' }), { target: { value: '2.0.0' } });
    fireEvent.click(screen.getByRole('button', { name: '导入为新草案' }));
    await waitFor(() => expect(ontologyApi.importBundle).toHaveBeenCalledExactlyOnceWith({
      bundle,
      version: '2.0.0',
      name: '合同',
      domain: '合同管理',
      sourceBindings: { 'source-1': 1 },
    }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(onImported).toHaveBeenCalledWith(result);
  });

  it('requires an explicit target when the source name is ambiguous', async () => {
    const onImported = mount([sources[0], { ...sources[0], id: 4 }, sources[2]]);
    await open();
    await upload(bundle);
    fireEvent.change(screen.getByRole('textbox', { name: '新版本号' }), { target: { value: '2.0.0' } });
    fireEvent.click(screen.getByRole('button', { name: '导入为新草案' }));
    expect(await screen.findByText('模型包的每个来源都必须绑定目标数据源。')).toBeTruthy();
    expect(ontologyApi.importBundle).not.toHaveBeenCalled();
    expect(onImported).not.toHaveBeenCalled();
  });

  it('keeps the parsed file and entered version after a target schema refusal', async () => {
    vi.mocked(ontologyApi.importBundle).mockRejectedValueOnce(
      new ApiError('目标数据源中找不到表 contract（来源 source-1），模型包未导入。'),
    );
    mount();
    await open();
    await upload(bundle);
    const version = screen.getByRole('textbox', { name: '新版本号' });
    fireEvent.change(version, { target: { value: '2.0.0' } });
    fireEvent.click(screen.getByRole('button', { name: '导入为新草案' }));
    expect(await screen.findByText(/找不到表 contract/)).toBeTruthy();
    expect(version).toHaveProperty('value', '2.0.0');
    expect(screen.getAllByText('contract.model.json')).toHaveLength(2);
    expect(screen.getByRole('dialog')).toBeTruthy();
  });

  it('shows a wrong file as an error rather than submitting an empty bundle', async () => {
    mount();
    await open();
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File(['{"format":"wrong"}'], 'wrong.json', { type: 'application/json' });
    fireEvent.change(input, { target: { files: [file] } });
    expect(await screen.findByText('文件不是受支持的本体模型包，请检查格式和版本。')).toBeTruthy();
    expect(screen.queryByRole('textbox', { name: '新版本号' })).toBeNull();
    expect(ontologyApi.importBundle).not.toHaveBeenCalled();
  });

  it('offers the complete flow in English', async () => {
    window.history.replaceState({}, '', '/?lang=en');
    mount();
    fireEvent.click(screen.getByRole('button', { name: /Import model bundle/ }));
    expect(await screen.findByText(/no credentials or instance data/)).toBeTruthy();
    expect(screen.getByText('Choose or drop a model bundle JSON file')).toBeTruthy();
  });
});
