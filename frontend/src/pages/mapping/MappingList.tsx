import { useContext, useEffect, useRef, useState } from 'react';
import {
  Alert, Button, Card, Checkbox, Descriptions, Empty, Input, Modal,
  Segmented, Select, Space, Table, Tag, Typography, message,
} from 'antd';
import api, { ontologyApi, requestErrorMessage } from '../../api';
import { AuthContext } from '../../auth/context';
import { CAPABILITIES } from '../../auth/session';
import { useIdParam } from '../../hooks/useIdParam';
import { useTabParam } from '../../hooks/useTabParam';
import { MAPPING_STATUS, MAPPING_TYPE, ONTOLOGY_STATUS } from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import type { OntologyDetail, Ontology, SemanticMapping } from '../../types';
import MappingCanvas from './MappingCanvas';

const PAGE_SIZE = 50;
type Review = { ids?: number[]; decision: string; note: string };

export default function MappingList() {
  const auth = useContext(AuthContext);
  const label = useLabel();
  const t = useT();
  const [ontologies, setOntologies] = useState<Ontology[]>([]);
  const [listError, setListError] = useState('');
  const [listRetry, setListRetry] = useState(0);
  const [ontologyId, setOntologyId] = useIdParam('ontology');
  const [filter, setFilter] = useTabParam('all', 'status');
  const status = ['pending', 'confirmed', 'rejected'].includes(filter) ? filter : 'all';
  const scope = `${ontologyId}:${status}`;
  const [position, setPosition] = useState({ scope: '', page: 1 });
  const page = position.scope === scope ? position.page : 1;
  const [mappings, setMappings] = useState<SemanticMapping[]>([]);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState<number[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [retry, setRetry] = useState(0);
  const [review, setReview] = useState<Review | null>(null);
  const [reviewError, setReviewError] = useState('');
  const [saving, setSaving] = useState(false);
  const [viewParam, setViewParam] = useTabParam('table', 'view');
  const view = viewParam === 'graph' ? 'graph' : 'table';
  const [focusedMappingId, setFocusedMappingId] = useState<number | null>(null);
  const [mappingDetail, setMappingDetail] = useState<OntologyDetail | null>(null);
  const pending = useRef(false);
  const current = ontologies.find(item => item.id === ontologyId);
  const frozen = current != null && !['draft', 'reviewing'].includes(current.status);
  const allowed = !!auth?.can(CAPABILITIES.review) && current != null && !frozen && !listError;

  useEffect(() => {
    let active = true;
    setListError('');
    ontologyApi.list().then(items => {
      if (active) setOntologies(items);
    }).catch(cause => {
      if (active) setListError(requestErrorMessage(cause, t('mapping.loadOntologiesFailed')));
    });
    return () => { active = false; };
  }, [t, listRetry]);

  useEffect(() => {
    if (ontologyId == null && ontologies.length) {
      // An empty or retired version sorts first often enough that "open the mapping page"
      // showed a blank queue while a usable draft sat behind the selector. Start on the model
      // with the most objects; it is the one a reader is most likely working on.
      const richest = [...ontologies].sort((left, right) => (right.objectCount ?? 0) - (left.objectCount ?? 0))[0];
      setOntologyId(richest.id);
    }
  }, [ontologies, ontologyId, setOntologyId]);

  useEffect(() => {
    let active = true;
    setMappings([]);
    setTotal(0);
    setSelected([]);
    setReview(null);
    setLoadError('');
    setLoading(false);
    if (ontologyId == null) return;
    setLoading(true);
    ontologyApi.getMappings(ontologyId, {
      ...(status === 'all' ? {} : { status }),
      limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE,
    }).then(data => {
      if (!active) return;
      // A review can remove the last row from a filtered final page.
      const last = Math.max(1, Math.ceil(data.pagination.total / PAGE_SIZE));
      if (page > last) { setPosition({ scope, page: last }); return; }
      setMappings(data.items);
      setTotal(data.pagination.total);
    }).catch(cause => {
      if (active) setLoadError(requestErrorMessage(cause, t('mapping.loadMappingsFailed')));
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [ontologyId, status, page, scope, retry, t]);

  useEffect(() => {
    setMappingDetail(null);
    if (ontologyId == null) return;
    let active = true;
    api.get<OntologyDetail>(`/ontologies/${ontologyId}`)
      .then(response => { if (active) setMappingDetail(response.data); })
      .catch(() => { if (active) setMappingDetail(null); });
    return () => { active = false; };
  }, [ontologyId]);

  const begin = (ids?: number[], decision = 'confirmed') => {
    setReviewError('');
    setReview({ ids, decision, note: '' });
  };

  const submit = async () => {
    if (pending.current || review == null || ontologyId == null || !allowed) return;
    pending.current = true;
    setSaving(true);
    setReviewError('');
    try {
      const result = await ontologyApi.reviewMappings(ontologyId, {
        status: review.decision, note: review.note,
        ...(review.ids == null ? {} : { mappingIds: review.ids }),
      });
      message.success(t(review.decision === 'confirmed' ? 'mapping.bulkConfirmDone' : 'mapping.bulkRejectDone', {
        count: result.reviewedCount,
      }));
      setReview(null);
      setRetry(value => value + 1);
    } catch (cause) {
      setReviewError(requestErrorMessage(cause, t('mapping.reviewFailed')));
    } finally {
      pending.current = false;
      setSaving(false);
    }
  };

  const columns = [
    ...(allowed ? [{
      title: t('mapping.selection'), key: 'selection',
      render: (_: unknown, row: SemanticMapping) => row.status === 'pending'
        ? <Checkbox
          aria-label={t('mapping.selectRow', { id: row.id })}
          checked={selected.includes(row.id)}
          disabled={saving}
          onChange={event => setSelected(previous => event.target.checked
            ? [...previous, row.id] : previous.filter(id => id !== row.id))}
        >{t('mapping.select')}</Checkbox>
        : t('mapping.reviewed'),
    }] : []),
    { title: t('mapping.colMappingType'), dataIndex: 'mappingType', key: 'mappingType',
      render: (value: string) => <Tag>{label(MAPPING_TYPE, value)}</Tag> },
    { title: t('mapping.colSourceTable'), dataIndex: 'sourceTable', key: 'sourceTable' },
    { title: t('mapping.colSourceColumn'), dataIndex: 'sourceColumn', key: 'sourceColumn',
      render: (value: string) => value || '-' },
    { title: t('mapping.colTargetObject'), dataIndex: 'targetObjectCode', key: 'targetObjectCode',
      render: (value: string) => <Tag color="blue">{value}</Tag> },
    { title: t('mapping.colTargetAttribute'), dataIndex: 'targetAttributeCode', key: 'targetAttributeCode',
      render: (value: string) => value || '-' },
    { title: t('mapping.colConfidence'), dataIndex: 'confidence', key: 'confidence',
      render: (value: number) => `${(value * 100).toFixed(0)}%` },
    { title: t('mapping.colStatus'), dataIndex: 'status', key: 'status',
      render: (value: string) => <Tag color={value === 'confirmed' ? 'green' : value === 'pending' ? 'orange' : 'default'}>
        {label(MAPPING_STATUS, value)}
      </Tag> },
    { title: t('mapping.colReviewer'), dataIndex: 'reviewer', key: 'reviewer',
      render: (value: string) => value || '-' },
    ...(allowed ? [{
      title: t('mapping.reviewAction'), key: 'actions',
      render: (_: unknown, row: SemanticMapping) => <Button
        disabled={row.status !== 'pending' || saving} onClick={() => begin([row.id])}
      >{t('mapping.reviewAction')}</Button>,
    }] : []),
  ];
  const disabled = !allowed || loading || !!loadError || !!listError || saving;
  /**
   * Fill in the physical column a table-level mapping stands for.
   *
   * Some scan paths write `column_to_object` with an empty `sourceColumn`; drawing those
   * without their attributes collapses every edge onto one "table-level" row, which reads as
   * if the source had one column. The ontology detail carries the attribute's source column,
   * so the canvas can draw the real one without changing the mapping record itself.
   */
  const displayMappings = mappings.map(mapping => {
    const object = mappingDetail?.objects.find(item => item.code === mapping.targetObjectCode);
    const attribute = mappingDetail?.attributes.find(item => (
      item.objectCode === mapping.targetObjectCode && item.code === mapping.targetAttributeCode
    ));
    return {
      ...mapping,
      sourceTable: mapping.sourceTable || object?.sourceTable || '',
      sourceColumn: mapping.sourceColumn || attribute?.sourceColumn || '',
    };
  });
  const focusedMapping = displayMappings.find(mapping => mapping.id === focusedMappingId) ?? null;

  return <Space orientation="vertical" style={{ width: '100%' }} size={16}>
    <Typography.Title level={3}>{t('mapping.title')}</Typography.Title>
    <Card>
      <Space wrap>
        <Select
          aria-label={t('mapping.ontologyLabel')}
          style={{ minWidth: 300 }}
          placeholder={t('mapping.ontologyPlaceholder')}
          value={ontologyId ?? undefined}
          disabled={saving}
          onChange={value => { setSelected([]); setOntologyId(value); }}
          options={ontologies.map(item => ({
            value: item.id, label: t('mapping.ontologyOption', {
              name: item.name, version: item.version, status: label(ONTOLOGY_STATUS, item.status),
            }),
          }))}
        />
        <Select
          aria-label={t('mapping.statusFilter')}
          value={status}
          style={{ minWidth: 160 }}
          disabled={saving}
          onChange={value => { setSelected([]); setFilter(value); }}
          options={[
            { value: 'all', label: t('mapping.allStatuses') },
            ...['pending', 'confirmed', 'rejected'].map(value => ({ value, label: label(MAPPING_STATUS, value) })),
          ]}
        />
        <Button disabled={disabled || selected.length === 0} onClick={() => begin(selected)}>
          {t('mapping.reviewSelected', { count: selected.length })}
        </Button>
        <Button disabled={disabled} onClick={() => begin(undefined, 'confirmed')}>{t('mapping.bulkConfirm')}</Button>
        <Button disabled={disabled} onClick={() => begin(undefined, 'rejected')}>{t('mapping.bulkReject')}</Button>
        <Button disabled={loading || saving || ontologyId == null} onClick={() => setRetry(value => value + 1)}>
          {t('mapping.refresh')}
        </Button>
        <Segmented
          value={view}
          disabled={saving}
          onChange={value => setViewParam(String(value))}
          options={[
            { value: 'table', label: t('mapping.viewTable') },
            { value: 'graph', label: t('mapping.viewGraph') },
          ]}
        />
      </Space>
    </Card>
    {frozen && <Alert type="info" showIcon title={t('mapping.frozen')} />}
    {listError && <Alert type="error" title={listError} action={
      <Button onClick={() => setListRetry(value => value + 1)}>{t('mapping.retry')}</Button>
    } />}
    {loadError && <Alert type="error" title={loadError} action={
      <Button onClick={() => setRetry(value => value + 1)}>{t('mapping.retry')}</Button>
    } />}
    <Card>
      {ontologyId == null
        ? <Empty description={<Space orientation="vertical">
          <Typography.Text strong>{t('mapping.noOntologies')}</Typography.Text>
          <Typography.Text type="secondary">{t('mapping.noOntologiesHint')}</Typography.Text>
        </Space>} />
        : loadError ? null
        : view === 'graph' ? <Space orientation="vertical" style={{ width: '100%' }} size={12}>
          <MappingCanvas
            mappings={displayMappings}
            selectedId={focusedMappingId}
            onSelect={mapping => {
              setFocusedMappingId(mapping.id);
              setSelected([mapping.id]);
            }}
          />
          {focusedMapping && <Card size="small" title={t('mapping.graphSelected')}>
            <Descriptions size="small" column={2}>
              <Descriptions.Item label={t('mapping.colSourceTable')}>{focusedMapping.sourceTable}</Descriptions.Item>
              <Descriptions.Item label={t('mapping.colSourceColumn')}>{focusedMapping.sourceColumn || '—'}</Descriptions.Item>
              <Descriptions.Item label={t('mapping.colTargetObject')}>{focusedMapping.targetObjectCode}</Descriptions.Item>
              <Descriptions.Item label={t('mapping.colTargetAttribute')}>{focusedMapping.targetAttributeCode || '—'}</Descriptions.Item>
              <Descriptions.Item label={t('mapping.colStatus')}>
                <Tag color={focusedMapping.status === 'confirmed' ? 'green' : focusedMapping.status === 'pending' ? 'orange' : 'default'}>
                  {label(MAPPING_STATUS, focusedMapping.status)}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label={t('mapping.colConfidence')}>{`${(focusedMapping.confidence * 100).toFixed(0)}%`}</Descriptions.Item>
              <Descriptions.Item label={t('mapping.evidence')} span={2}>
                <span style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
                  {focusedMapping.evidence || t('mapping.noEvidence')}
                </span>
              </Descriptions.Item>
            </Descriptions>
            {allowed && focusedMapping.status === 'pending' && (
              <Button type="primary" disabled={saving} onClick={() => begin([focusedMapping.id])}>
                {t('mapping.reviewAction')}
              </Button>
            )}
          </Card>}
        </Space> : <Table<SemanticMapping>
          columns={columns}
          dataSource={mappings}
          rowKey="id"
          loading={loading}
          locale={{ emptyText: t(status === 'all' ? 'mapping.noMappings' : 'mapping.noFilteredMappings') }}
          pagination={{
            current: page, pageSize: PAGE_SIZE, total, showSizeChanger: false,
            disabled: saving,
            showTotal: count => t('mapping.totalRows', { count }),
            onChange: next => { setSelected([]); setPosition({ scope, page: next }); },
          }}
          expandable={{
            expandedRowRender: row => <Descriptions column={1} size="small">
              <Descriptions.Item label={t('mapping.sourceRef')}>{row.sourceRef}</Descriptions.Item>
              <Descriptions.Item label={t('mapping.targetRef')}>{row.targetRef}</Descriptions.Item>
              <Descriptions.Item label={t('mapping.evidence')}>
                <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', margin: 0 }}>
                  {row.evidence || t('mapping.noEvidence')}
                </pre>
              </Descriptions.Item>
              <Descriptions.Item label={t('mapping.reviewedAt')}>
                {typeof row.reviewedAt === 'string' ? row.reviewedAt : t('mapping.notReviewed')}
              </Descriptions.Item>
            </Descriptions>,
          }}
        />}
    </Card>
    {review && <Modal
      open title={t('mapping.reviewAction')}
      okText={t('mapping.submitReview')} cancelText={t('shell.common.cancel')}
      confirmLoading={saving} cancelButtonProps={{ disabled: saving }}
      closable={!saving} keyboard={!saving} mask={{ closable: !saving }}
      onCancel={() => { if (!pending.current) setReview(null); }}
      onOk={() => void submit()}
    >
      <Alert type={review.ids == null ? 'warning' : 'info'} showIcon
        title={t(review.ids == null ? 'mapping.allPendingScope' : 'mapping.selectionScope',
          { count: review.ids?.length ?? 0 })}
        description={t('mapping.scopeOntology', { name: current?.name ?? '', version: current?.version ?? '' })}
        style={{ marginBottom: 16 }}
      />
      {reviewError && <Alert type="error" title={reviewError} style={{ marginBottom: 16 }} />}
      <Space orientation="vertical" style={{ width: '100%' }}>
        <Select
          aria-label={t('mapping.decision')}
          style={{ width: '100%' }} value={review.decision} disabled={saving}
          onChange={value => setReview({ ...review, decision: value })}
          options={['confirmed', 'rejected'].map(value => ({ value, label: label(MAPPING_STATUS, value) }))}
        />
        <Input.TextArea
          aria-label={t('mapping.note')}
          placeholder={t('mapping.note')} value={review.note} disabled={saving} maxLength={2000}
          onChange={event => setReview({ ...review, note: event.target.value })}
        />
        {reviewError && <Button disabled={saving} onClick={() => setRetry(value => value + 1)}>
          {t('mapping.refresh')}
        </Button>}
      </Space>
    </Modal>}
  </Space>;
}
