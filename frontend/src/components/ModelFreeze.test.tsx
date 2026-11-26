// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { knowledgeApi, ontologyApi } from '../api';
import { LocaleProvider } from '../i18n/locale';
import type { Ontology } from '../types';
import KnowledgeBase from '../pages/knowledge/KnowledgeBase';
import RuleList from '../pages/rules/RuleList';
import WorkflowManager from '../pages/workflow/WorkflowManager';

vi.mock('../api', async () => {
  const actual = await vi.importActual<typeof import('../api')>('../api');
  return {
    ...actual,
    ontologyApi: {
      list: vi.fn(),
      getRules: vi.fn().mockResolvedValue({
        items: [{ id: 1, code: 'positive', name: 'Positive', scopeObjectCode: 'orders', expression: 'amount > 0', status: 'published' }],
        pagination: { total: 1 },
      }),
    },
    knowledgeApi: {
      listDocuments: vi.fn().mockResolvedValue([]),
      listEntries: vi.fn().mockResolvedValue({ items: [
        { id: 1, citation: 'Article 1', content: 'Positive amounts only.', objectCode: 'orders', status: 'confirmed' },
      ] }),
    },
    workflowApi: {
      list: vi.fn().mockResolvedValue([
        { id: 1, ontologyId: 1, objectCode: 'orders', name: 'Approval', initialState: 'draft' },
      ]),
    },
  };
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function setup(status: string, Component: React.ComponentType) {
  vi.mocked(ontologyApi.list).mockResolvedValue([
    { id: 1, name: 'Orders', version: '1', status, domain: 'sales' } as Ontology,
  ]);
  render(<MemoryRouter><LocaleProvider><Component /></LocaleProvider></MemoryRouter>);
}

describe('frozen model controls', () => {
  it.each(['published', 'deprecated'])('disables rule mutation controls for %s versions', async (status) => {
    setup(status, RuleList);
    const toggle = await screen.findByRole('switch');
    expect(toggle).toHaveProperty('disabled', true);
    expect(screen.getByRole('button', { name: /新建规则/ })).toHaveProperty('disabled', true);
    expect(await screen.findByText('模型定义已冻结')).toBeTruthy();
  });

  it.each(['published', 'deprecated'])('disables knowledge upload and review for %s versions', async (status) => {
    setup(status, KnowledgeBase);
    await waitFor(() => expect(knowledgeApi.listEntries).toHaveBeenCalled());
    expect(await screen.findByText('模型定义已冻结')).toBeTruthy();
    expect(screen.getByRole('button', { name: /审核/ })).toHaveProperty('disabled', true);
    expect(screen.getByRole('button', { name: /上传文档/ })).toHaveProperty('disabled', true);
  });

  it.each(['published', 'deprecated'])('disables deleting %s workflow definitions while keeping runtime actions', async (status) => {
    setup(status, WorkflowManager);
    await screen.findByText('Approval');
    expect(screen.getByLabelText('确认删除？')).toHaveProperty('disabled', true);
    expect(screen.getByText('转移').closest('button')).toHaveProperty('disabled', false);
    expect(screen.getByText('历史').closest('button')).toHaveProperty('disabled', false);
  });

  it.each(['draft', 'reviewing'])('keeps a %s rule editable', async (status) => {
    setup(status, RuleList);
    expect(await screen.findByRole('switch')).toHaveProperty('disabled', false);
    expect(screen.getByRole('button', { name: /新建规则/ })).toHaveProperty('disabled', false);
    expect(screen.queryByText('模型定义已冻结')).toBeNull();
  });

  it.each(['draft', 'reviewing'])('keeps knowledge upload and review enabled for %s versions', async (status) => {
    setup(status, KnowledgeBase);
    await screen.findByText('Positive amounts only.');
    await waitFor(() => expect(screen.getByRole('button', { name: /审核/ })).toHaveProperty('disabled', false));
    expect(screen.getByRole('button', { name: /上传文档/ })).toHaveProperty('disabled', false);
    expect(screen.queryByText('模型定义已冻结')).toBeNull();
  });

  it.each(['draft', 'reviewing'])('keeps %s workflow definitions editable after loading their ontology', async (status) => {
    setup(status, WorkflowManager);
    await screen.findByText('Approval');
    await waitFor(() => expect(screen.getByLabelText('确认删除？')).toHaveProperty('disabled', false));
    expect(screen.getByText('转移').closest('button')).toHaveProperty('disabled', false);
    expect(screen.getByText('历史').closest('button')).toHaveProperty('disabled', false);
  });
});
