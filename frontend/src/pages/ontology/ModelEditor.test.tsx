// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AuthContext } from '../../auth/context';
import { LocaleProvider } from '../../i18n/locale';
import { ApiError, ontologyApi } from '../../api';
import type { OntologyDetail } from '../../types';
import ModelEditor from './ModelEditor';

vi.mock('../../api', async () => {
  const actual = await vi.importActual<typeof import('../../api')>('../../api');
  return {
    ...actual,
    ontologyApi: {
      ...actual.ontologyApi,
      modelCatalog: vi.fn().mockResolvedValue({
        tables: [{ id: 10, name: 'customer', source: 'CRM', columns: [{ id: 11, name: 'Name', dataType: 'text' }] }],
        dataTypes: ['text'], cardinalities: ['many_to_one'], relationKinds: ['association'],
      }),
      saveModelElement: vi.fn().mockResolvedValue({}),
      deleteModelElement: vi.fn().mockResolvedValue({}),
    },
  };
});

const detail = {
  ontology: { id: 1, status: 'draft' },
  objects: [{ id: 2, code: 'customer', name: 'Customer', sourceTableId: 10, description: 'CRM customer', sourceTable: 'customer' }],
  attributes: [], relations: [], mappings: [], rules: [],
} as unknown as OntologyDetail;

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function editor(allowed = true, current = detail) {
  const changed = vi.fn().mockResolvedValue(undefined);
  render(
    <LocaleProvider>
      <AuthContext.Provider value={{
        user: null, initializing: false, signIn: vi.fn(), signOut: vi.fn(), can: () => allowed,
      }}>
        <ModelEditor kind="objects" detail={current} element={current.objects[0]} onChanged={changed} />
      </AuthContext.Provider>
    </LocaleProvider>,
  );
  return changed;
}

describe('draft model editor', () => {
  it('edits a declaration using its source id, sends no summary-only fields and refreshes the model', async () => {
    const changed = editor();
    fireEvent.click(screen.getByRole('button', { name: '编辑' }));
    const name = await screen.findByLabelText('名称');
    expect(screen.getByLabelText('编码')).toHaveProperty('disabled', true);
    fireEvent.change(name, { target: { value: 'Customer account' } });
    fireEvent.click(screen.getByRole('button', { name: '保 存' }));
    await waitFor(() => expect(ontologyApi.saveModelElement).toHaveBeenCalledWith(1, 'objects', {
      code: 'customer', name: 'Customer account', sourceTableId: 10, description: 'CRM customer',
    }, 2));
    await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  });

  it('keeps a rejected save visible with the entered values', async () => {
    vi.mocked(ontologyApi.saveModelElement).mockRejectedValueOnce(new ApiError('Dependency conflict'));
    const changed = editor();
    fireEvent.click(screen.getByRole('button', { name: '编辑' }));
    const name = await screen.findByLabelText('名称');
    fireEvent.change(name, { target: { value: 'Keep my input' } });
    fireEvent.click(screen.getByRole('button', { name: '保 存' }));
    await screen.findByText('Dependency conflict');
    expect(screen.getByLabelText('名称')).toHaveProperty('value', 'Keep my input');
    expect(changed).not.toHaveBeenCalled();
  });

  it('does not offer mutations to readers or for a published version', () => {
    editor(false);
    expect(screen.queryByRole('button')).toBeNull();
    cleanup();
    editor(true, { ...detail, ontology: { ...detail.ontology, status: 'published' } });
    expect(screen.queryByRole('button')).toBeNull();
    expect(ontologyApi.modelCatalog).not.toHaveBeenCalled();
  });
});
