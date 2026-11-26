import type { DataSource, OntologyBundleSource } from '../../types';

export interface ParsedOntologyBundle {
  bundle: Record<string, unknown>;
  sources: OntologyBundleSource[];
  name: string;
  domain: string;
  version: string;
}

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

/**
 * Parse the file before uploading it so source bindings can be chosen explicitly.
 *
 * The server remains authoritative. This guards the shape a person can fix here -- a
 * wrong file, a truncated source list -- and never claims that a target source or
 * column exists.
 */
export function parseOntologyBundle(raw: string): ParsedOntologyBundle {
  let value: unknown;
  try {
    value = JSON.parse(raw) as unknown;
  } catch {
    throw new Error('root');
  }
  if (value === null || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error('root');
  }
  const bundle = value as Record<string, unknown>;
  const supported = bundle.format === 'aletheia.model-bundle' && (
    (bundle.formatVersion === 1 && bundle.scope === 'core-model')
    || (bundle.formatVersion === 2 && bundle.scope === 'full-model')
  );
  if (!supported) {
    throw new Error('format');
  }
  const metadata = bundle.ontology;
  if (metadata === null || typeof metadata !== 'object' || Array.isArray(metadata)) {
    throw new Error('ontology');
  }
  const heading = metadata as Record<string, unknown>;
  const name = text(heading.name);
  const domain = text(heading.domain);
  const version = text(heading.version);
  if (!name || !domain || !version) throw new Error('ontology');
  const rawSources = bundle.sources;
  if (!Array.isArray(rawSources)) throw new Error('sources');
  const seen = new Set<string>();
  const sources = rawSources.map((item): OntologyBundleSource => {
    if (item === null || typeof item !== 'object' || Array.isArray(item)) throw new Error('sources');
    const source = item as Record<string, unknown>;
    const key = text(source.key);
    const sourceName = text(source.name);
    const sourceType = text(source.sourceType);
    const tables = source.tables;
    if (!key || seen.has(key) || !Array.isArray(tables) || !tables.every(table => typeof table === 'string')) {
      throw new Error('sources');
    }
    seen.add(key);
    return { key, name: sourceName || key, sourceType, tables: tables as string[] };
  });
  return { bundle, sources, name, domain, version };
}

export function suggestedBinding(source: OntologyBundleSource, dataSources: DataSource[]): number | undefined {
  const exact = dataSources.filter(item => item.name === source.name && item.sourceType === source.sourceType);
  if (exact.length === 1) return exact[0].id;
  const named = dataSources.filter(item => item.name === source.name);
  return named.length === 1 ? named[0].id : undefined;
}

export function bundleCount(bundle: Record<string, unknown>, field: string): number {
  const counts = bundle.counts;
  if (counts === null || typeof counts !== 'object' || Array.isArray(counts)) return 0;
  const value = (counts as Record<string, unknown>)[field];
  return typeof value === 'number' ? value : 0;
}
