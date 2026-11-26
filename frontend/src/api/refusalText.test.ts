import { afterEach, describe, expect, it } from 'vitest';
import { refusalText } from './index';
import { LOCALE_STORAGE_KEY } from '../i18n/translate';

const realWindow = (globalThis as { window?: unknown }).window;

afterEach(() => {
  (globalThis as { window?: unknown }).window = realWindow;
});

function withEnglish(): void {
  (globalThis as { window?: unknown }).window = {
    localStorage: { getItem: (key: string) => (key === LOCALE_STORAGE_KEY ? 'en' : null) },
  };
}

describe('refusalText', () => {
  it('speaks the reader’s language and translates the status fact', () => {
    withEnglish();
    expect(refusalText('codegen_requires_published', {
      ontologyId: 7, status: 'reviewing',
    })).toBe('Ontology 7 is currently In review. Publish it before downloading code.');
    expect(refusalText('ontology_not_publishable', {
      status: 'deprecated',
    })).toBe('An ontology in the “Deprecated” state cannot be published.');
  });

  it('falls back rather than printing a raw fact or an unknown code', () => {
    withEnglish();
    expect(refusalText('codegen_requires_published', { ontologyId: 7 })).toBe('');
    expect(refusalText('not_a_real_code', { status: 'draft' })).toBe('');
    expect(refusalText('codegen_requires_published', {
      ontologyId: 7, status: 'new_backend_state',
    })).toContain('new_backend_state');
  });
});
