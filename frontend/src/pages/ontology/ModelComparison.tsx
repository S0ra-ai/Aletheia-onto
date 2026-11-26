import { useEffect, useState } from 'react';
import { Alert, Button, Empty, Select, Space, Table, Tag, Typography } from 'antd';
import { ontologyApi, requestErrorMessage } from '../../api';
import { useIdParam } from '../../hooks/useIdParam';
import { MAPPING_STATUS, MODEL_COMPARISON_CHANGE, MODEL_COMPARISON_KIND, RULE_STATUS } from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import type { ModelComparisonChange, ModelComparisonResult, Ontology } from '../../types';

function display(value: unknown): string {
  return typeof value === 'string' ? value : JSON.stringify(value, null, 2);
}

export default function ModelComparison({ ontology }: { ontology: Ontology }) {
  const t = useT();
  const label = useLabel();
  const [base, setBase] = useIdParam('base');
  const [versions, setVersions] = useState<Ontology[]>([]);
  const [listError, setListError] = useState('');
  const [listRetry, setListRetry] = useState(0);
  const [result, setResult] = useState<ModelComparisonResult | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [reviews, setReviews] = useState(false);
  const [page, setPage] = useState({ current: 1, size: 20 });
  const [retry, setRetry] = useState(0);
  const { current: pageNumber, size: pageSize } = page;

  useEffect(() => {
    let active = true;
    setListError('');
    ontologyApi.list().then(items => {
      if (active) setVersions(items.filter(item => item.id !== ontology.id));
    }).catch(cause => {
      if (active) setListError(requestErrorMessage(cause, t('ontology.compareVersionsFailed')));
    });
    return () => { active = false; };
  }, [ontology.id, t, listRetry]);

  useEffect(() => {
    let active = true;
    setResult(null);
    setError('');
    setLoading(false);
    if (base == null) return;
    setLoading(true);
    ontologyApi.compare(ontology.id, base, {
      reviews, limit: pageSize, offset: (pageNumber - 1) * pageSize,
    }).then(data => {
      if (active) setResult(data);
    }).catch(cause => {
      if (active) setError(requestErrorMessage(cause, t('ontology.compareLoadFailed')));
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [ontology, base, reviews, pageNumber, pageSize, t, retry]);

  const columns = [
    { title: t('ontology.compareKind'), dataIndex: 'kind', key: 'kind', render: (kind: string) => label(MODEL_COMPARISON_KIND, kind) },
    {
      title: t('ontology.compareElement'), key: 'identity',
      render: (_: unknown, row: ModelComparisonChange) => row.identity.length
        ? row.identity.map(display).join(' / ') : ontology.name,
    },
    {
      title: t('ontology.compareChange'), dataIndex: 'change', key: 'change',
      render: (change: string) => <Tag color={{ added: 'green', removed: 'red', modified: 'orange' }[change]}>{label(MODEL_COMPARISON_CHANGE, change)}</Tag>,
    },
    { title: t('ontology.compareFields'), key: 'fields', render: (_: unknown, row: ModelComparisonChange) => row.fields.join(', ') },
  ];
  const fieldValue = (row: ModelComparisonChange, field: string, value: unknown) => {
    if (field === 'status' && typeof value === 'string') {
      if (row.kind === 'rules') return label(RULE_STATUS, value);
      if (['mappings', 'knowledgeDocuments', 'knowledgeEntries'].includes(row.kind)) return label(MAPPING_STATUS, value);
    }
    return display(value);
  };
  const counts = result?.summary[reviews ? 'reviews' : 'declarations'];

  return <Space orientation="vertical" style={{ width: '100%' }} size={16}>
    <Alert type="info" showIcon title={t('ontology.compareHint')} />
    <Space wrap>
      <Select
        aria-label={t('ontology.compareBase')}
        placeholder={t('ontology.compareBase')}
        style={{ minWidth: 280 }}
        value={base}
        showSearch
        optionFilterProp="label"
        onChange={value => { setPage(previous => ({ ...previous, current: 1 })); setBase(value); }}
        options={versions.map(item => ({ value: item.id, label: `${item.name} v${item.version}` }))}
      />
      <Select
        aria-label={t('ontology.compareScope')}
        value={reviews ? 'reviews' : 'declarations'}
        style={{ minWidth: 160 }}
        onChange={value => { setPage(previous => ({ ...previous, current: 1 })); setReviews(value === 'reviews'); }}
        options={[
          { value: 'declarations', label: t('ontology.compareDeclarations') },
          { value: 'reviews', label: t('ontology.compareReviews') },
        ]}
      />
      <Button disabled={base == null || loading} onClick={() => setRetry(value => value + 1)}>{t('ontology.compareRefresh')}</Button>
    </Space>
    {listError && <Alert type="error" title={listError} action={<Button onClick={() => setListRetry(value => value + 1)}>{t('ontology.retry')}</Button>} />}
    {error && <Alert type="error" title={error} action={<Button onClick={() => setRetry(value => value + 1)}>{t('ontology.retry')}</Button>} />}
    {result && <Space orientation="vertical">
      <Typography.Text strong>{result.base.name} v{result.base.version} → {result.target.name} v{result.target.version}</Typography.Text>
      <Typography.Text>{t('ontology.compareCounts', counts ? { ...counts } : {})}</Typography.Text>
      <Typography.Text type="secondary">{result.permissionsIncluded ? t('ontology.comparePermissionsIncluded') : t('ontology.comparePermissionsExcluded')}</Typography.Text>
    </Space>}
    {!error && <Table<ModelComparisonChange>
      rowKey="id"
      columns={columns}
      dataSource={result?.items ?? []}
      loading={loading}
      locale={{ emptyText: <Empty description={t(
        base == null ? 'ontology.compareChooseBase' : result == null ? 'shell.app.loading' : 'ontology.compareEmpty',
      )} /> }}
      pagination={{
        current: page.current, pageSize: page.size, total: result?.pagination.total ?? 0,
        showSizeChanger: true,
        onChange: (current, size) => setPage({ current, size }),
      }}
      expandable={{
        expandedRowRender: row => <Table
          rowKey="field"
          pagination={false}
          dataSource={row.fields.map(field => ({
            field,
            before: row.before == null ? t('ontology.compareAbsent') : fieldValue(row, field, row.before[field]),
            after: row.after == null ? t('ontology.compareAbsent') : fieldValue(row, field, row.after[field]),
          }))}
          columns={[
            { title: t('ontology.compareFields'), dataIndex: 'field' },
            { title: t('ontology.compareBefore'), dataIndex: 'before', render: (value: string) => <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', margin: 0 }}>{value}</pre> },
            { title: t('ontology.compareAfter'), dataIndex: 'after', render: (value: string) => <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', margin: 0 }}>{value}</pre> },
          ]}
        />,
      }}
    />}
  </Space>;
}
