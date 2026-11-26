import React, { useContext, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Input,
  Modal,
  Segmented,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';

import { ontologyApi, requestErrorMessage } from '../../api';
import { AuthContext } from '../../auth/context';
import { CAPABILITIES } from '../../auth/session';
import { MAPPING_STATUS, MAPPING_TYPE } from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import type { OntologyDetail, SemanticMapping } from '../../types';
import MappingCanvas from '../mapping/MappingCanvas';

const { Text } = Typography;

const MappingsPanel: React.FC<{
  detail: OntologyDetail;
  onChanged: () => Promise<void>;
}> = ({ detail, onChanged }) => {
  const t = useT();
  const label = useLabel();
  const auth = useContext(AuthContext);
  // The table is the default because it is the review queue's accessible, screen-reader
  // friendly view; the connection view is one click away and is the better *overview*.
  const [view, setView] = useState<'table' | 'graph'>('table');
  const [selectedId, setSelectedId] = useState<number | null>(detail.mappings[0]?.id ?? null);
  const [decision, setDecision] = useState<'confirmed' | 'rejected'>('confirmed');
  const [reviewing, setReviewing] = useState<SemanticMapping | null>(null);
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [expandedId, setExpandedId] = useState<number | null>(null);

  const canReview = !!auth?.can(CAPABILITIES.review)
    && ['draft', 'reviewing'].includes(detail.ontology.status);
  const selected = detail.mappings.find((mapping) => mapping.id === selectedId) ?? null;
  const counts = useMemo(() => ({
    pending: detail.mappings.filter((mapping) => mapping.status === 'pending').length,
    confirmed: detail.mappings.filter((mapping) => mapping.status === 'confirmed').length,
    rejected: detail.mappings.filter((mapping) => mapping.status === 'rejected').length,
  }), [detail.mappings]);

  const startReview = (mapping: SemanticMapping, next: 'confirmed' | 'rejected') => {
    setReviewing(mapping);
    setDecision(next);
    setNote('');
    setError('');
  };

  const submitReview = async () => {
    if (!reviewing) return;
    setSaving(true);
    setError('');
    try {
      await ontologyApi.reviewMappings(detail.ontology.id, {
        status: decision,
        note,
        mappingIds: [reviewing.id],
      });
      message.success(t(decision === 'confirmed' ? 'mapping.bulkConfirmDone' : 'mapping.bulkRejectDone', { count: 1 }));
      setReviewing(null);
      await onChanged();
    } catch (cause) {
      setError(requestErrorMessage(cause, t('mapping.reviewFailed')));
    } finally {
      setSaving(false);
    }
  };

  const columns = [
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
    {
      title: t('mapping.reviewAction'),
      key: 'actions',
      width: 220,
      render: (_: unknown, row: SemanticMapping) => (
        <Space>
          <Button type="link" onClick={() => setExpandedId(expandedId === row.id ? null : row.id)}>
            {t('mapping.graphSelected')}
          </Button>
          {canReview && row.status === 'pending' && (
            <>
              <Button type="link" onClick={() => startReview(row, 'confirmed')}>{t('mapping.bulkConfirm')}</Button>
              <Button type="link" danger onClick={() => startReview(row, 'rejected')}>{t('mapping.bulkReject')}</Button>
            </>
          )}
        </Space>
      ),
    },
  ];

  return (
    <Card
      title={<Space>{t('mapping.title')}<Text type="secondary" style={{ fontWeight: 400, fontSize: 12 }}>{t('mapping.totalRows', { count: detail.mappings.length })}</Text></Space>}
      extra={(
        <Space wrap>
          <Tag color="orange">{t('mapping.graphPending')} {counts.pending}</Tag>
          <Tag color="green">{t('mapping.graphConfirmed')} {counts.confirmed}</Tag>
          <Tag>{t('mapping.graphRejected')} {counts.rejected}</Tag>
          <Segmented
            value={view}
            onChange={(value) => setView(value as 'table' | 'graph')}
            options={[
              { value: 'graph', label: t('mapping.viewGraph') },
              { value: 'table', label: t('mapping.viewTable') },
            ]}
          />
        </Space>
      )}
    >
      {view === 'graph' ? (
        <Space orientation="vertical" style={{ width: '100%' }} size={12}>
          <MappingCanvas
            mappings={detail.mappings}
            selectedId={selectedId}
            onSelect={(mapping) => setSelectedId(mapping.id)}
          />
          {selected && (
            <Card
              size="small"
              title={t('mapping.graphSelected')}
              extra={canReview && selected.status === 'pending' ? (
                <Space>
                  <Button type="primary" onClick={() => startReview(selected, 'confirmed')}>{t('mapping.bulkConfirm')}</Button>
                  <Button danger onClick={() => startReview(selected, 'rejected')}>{t('mapping.bulkReject')}</Button>
                </Space>
              ) : null}
            >
              <Descriptions size="small" column={2}>
                <Descriptions.Item label={t('mapping.colSourceTable')}>{selected.sourceTable}</Descriptions.Item>
                <Descriptions.Item label={t('mapping.colSourceColumn')}>{selected.sourceColumn || '—'}</Descriptions.Item>
                <Descriptions.Item label={t('mapping.colTargetObject')}>{selected.targetObjectCode}</Descriptions.Item>
                <Descriptions.Item label={t('mapping.colTargetAttribute')}>{selected.targetAttributeCode || '—'}</Descriptions.Item>
                <Descriptions.Item label={t('mapping.colStatus')}>
                  <Tag color={selected.status === 'confirmed' ? 'green' : selected.status === 'pending' ? 'orange' : 'default'}>
                    {label(MAPPING_STATUS, selected.status)}
                  </Tag>
                </Descriptions.Item>
                <Descriptions.Item label={t('mapping.colConfidence')}>{`${(selected.confidence * 100).toFixed(0)}%`}</Descriptions.Item>
                <Descriptions.Item label={t('mapping.sourceRef')} span={2}><Text code>{selected.sourceRef}</Text></Descriptions.Item>
                <Descriptions.Item label={t('mapping.targetRef')} span={2}><Text code>{selected.targetRef}</Text></Descriptions.Item>
                <Descriptions.Item label={t('mapping.evidence')} span={2}>
                  <span style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
                    {selected.evidence || t('mapping.noEvidence')}
                  </span>
                </Descriptions.Item>
              </Descriptions>
            </Card>
          )}
        </Space>
      ) : (
        <Table<SemanticMapping>
          rowKey="id"
          size="small"
          dataSource={detail.mappings}
          columns={columns}
          scroll={{ x: 900 }}
          onRow={(row) => ({ onClick: () => setSelectedId(row.id) })}
          expandable={{
            expandedRowKeys: expandedId == null ? [] : [expandedId],
            onExpandedRowsChange: (keys) => setExpandedId(keys.length ? Number(keys[keys.length - 1]) : null),
            expandedRowRender: (row) => (
              <Descriptions column={1} size="small">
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
              </Descriptions>
            ),
          }}
        />
      )}

      <Modal
        open={reviewing != null}
        title={t('mapping.reviewAction')}
        onCancel={() => { if (!saving) setReviewing(null); }}
        onOk={() => void submitReview()}
        okText={t('mapping.submitReview')}
        cancelText={t('shell.common.cancel')}
        confirmLoading={saving}
      >
        <Alert
          type={decision === 'confirmed' ? 'info' : 'warning'}
          showIcon
          title={label(MAPPING_STATUS, decision)}
          description={reviewing ? `${reviewing.sourceTable}.${reviewing.sourceColumn || '*'} → ${reviewing.targetObjectCode}.${reviewing.targetAttributeCode || '*'}` : ''}
          style={{ marginBottom: 16 }}
        />
        {error && <Alert type="error" showIcon title={t('mapping.reviewFailed')} description={error} style={{ marginBottom: 16 }} />}
        <Space orientation="vertical" style={{ width: '100%' }}>
          <Select
            style={{ width: '100%' }}
            value={decision}
            onChange={setDecision}
            options={['confirmed', 'rejected'].map((value) => ({ value, label: label(MAPPING_STATUS, value) }))}
          />
          <Input.TextArea
            rows={3}
            placeholder={t('mapping.note')}
            value={note}
            maxLength={2000}
            onChange={(event) => setNote(event.target.value)}
          />
        </Space>
      </Modal>
    </Card>
  );
};

export default MappingsPanel;
