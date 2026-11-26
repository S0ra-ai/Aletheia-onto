import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Progress,
  Row,
  Space,
  Statistic,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import { ThunderboltOutlined } from '@ant-design/icons';

import { ontologyApi, requestErrorMessage } from '../../api';
import { MAPPING_STATUS } from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import type { BusinessObject, ModelCatalog, OntologyDetail, SemanticMapping } from '../../types';
import MappingCanvas from '../mapping/MappingCanvas';

const { Text } = Typography;

const ObjectMappingPanel: React.FC<{
  detail: OntologyDetail;
  object: BusinessObject;
  editable: boolean;
  onChanged: () => Promise<void>;
}> = ({ detail, object, editable, onChanged }) => {
  const t = useT();
  const label = useLabel();
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [matching, setMatching] = useState(false);
  const [matchError, setMatchError] = useState('');
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const loadCatalog = useCallback(async () => {
    try {
      setCatalog(await ontologyApi.modelCatalog(detail.ontology.id));
    } catch {
      setCatalog(null);
    }
  }, [detail.ontology.id]);

  useEffect(() => { void loadCatalog(); }, [loadCatalog]);

  const attributes = useMemo(
    () => detail.attributes.filter((attribute) => attribute.objectCode === object.code),
    [detail.attributes, object.code],
  );
  const mappings = useMemo(
    () => detail.mappings.filter((mapping) => mapping.targetObjectCode === object.code),
    [detail.mappings, object.code],
  );
  const mappedAttributes = useMemo(
    () => new Set(mappings.map((mapping) => mapping.targetAttributeCode).filter(Boolean)),
    [mappings],
  );
  const mappable = attributes.filter((attribute) => !attribute.derived);
  const unmapped = mappable.filter((attribute) => !mappedAttributes.has(attribute.code));
  const pending = mappings.filter((mapping) => mapping.status === 'pending').length;
  const table = catalog?.tables.find((item) => item.id === object.sourceTableId);
  const mappedColumns = new Set(mappings.map((mapping) => mapping.sourceColumn).filter(Boolean));
  const unusedColumns = (table?.columns ?? []).filter((column) => !mappedColumns.has(column.name));
  const coverage = mappable.length === 0 ? 100 : Math.round(((mappable.length - unmapped.length) / mappable.length) * 100);
  const selected = mappings.find((mapping) => mapping.id === selectedId) ?? null;

  const autoMatch = async () => {
    setMatching(true);
    setMatchError('');
    try {
      const result = await ontologyApi.autoMatchObjectMappings(detail.ontology.id, object.code);
      if (result.created > 0) {
        message.success(t('objectType.autoMatchDone', { count: result.created }));
      } else {
        message.info(t('objectType.autoMatchNone'));
      }
      await onChanged();
      await loadCatalog();
    } catch (error) {
      setMatchError(requestErrorMessage(error, t('objectType.autoMatchFailed')));
    } finally {
      setMatching(false);
    }
  };

  const columns = [
    { title: t('mapping.colSourceTable'), dataIndex: 'sourceTable', key: 'sourceTable', width: 160 },
    { title: t('mapping.colSourceColumn'), dataIndex: 'sourceColumn', key: 'sourceColumn', width: 150, render: (value: string) => value ? <Text code>{value}</Text> : '—' },
    { title: t('mapping.colTargetAttribute'), dataIndex: 'targetAttributeCode', key: 'targetAttributeCode', width: 150, render: (value: string) => value ? <Text code>{value}</Text> : '—' },
    {
      title: t('mapping.colStatus'),
      dataIndex: 'status',
      key: 'status',
      width: 100,
      render: (value: string) => (
        <Tag color={value === 'confirmed' ? 'green' : value === 'pending' ? 'orange' : 'default'}>
          {label(MAPPING_STATUS, value)}
        </Tag>
      ),
    },
    { title: t('mapping.colConfidence'), dataIndex: 'confidence', key: 'confidence', width: 100, render: (value: number) => `${(value * 100).toFixed(0)}%` },
    {
      title: t('objectType.mappingEvidence'),
      dataIndex: 'evidence',
      key: 'evidence',
      render: (value: string) => value
        ? <Text ellipsis={{ tooltip: value }}>{value}</Text>
        : <Text type="secondary">{t('objectType.noEvidence')}</Text>,
    },
  ];

  return (
    <Space orientation="vertical" style={{ width: '100%' }} size={16}>
      <Card
        size="small"
        title={t('objectType.mappingHealth')}
        extra={editable ? (
          <Button
            type="primary"
            icon={<ThunderboltOutlined />}
            loading={matching}
            onClick={() => void autoMatch()}
          >
            {t('objectType.autoMatch')}
          </Button>
        ) : null}
      >
        <Typography.Paragraph type="secondary">{t('objectType.mappingHint')}</Typography.Paragraph>
        {matchError && <Alert type="error" showIcon title={matchError} style={{ marginBottom: 12 }} />}
        <Row gutter={16} align="middle">
          <Col xs={24} lg={7}>
            <Progress type="dashboard" percent={coverage} size={112} />
            <div style={{ textAlign: 'center' }}><Text type="secondary">{t('objectType.coverage')}</Text></div>
          </Col>
          <Col xs={12} lg={4}><Statistic title={t('objectType.mappedAttributes')} value={mappable.length - unmapped.length} /></Col>
          <Col xs={12} lg={4}><Statistic title={t('objectType.unmappedAttributes')} value={unmapped.length} /></Col>
          <Col xs={12} lg={4}><Statistic title={t('objectType.unusedColumns')} value={unusedColumns.length} /></Col>
          <Col xs={12} lg={5}><Statistic title={t('objectType.pendingMappings')} value={pending} /></Col>
        </Row>
        {unmapped.length > 0 && (
          <Alert
            style={{ marginTop: 12 }}
            type="warning"
            showIcon
            title={t('objectType.autoMatchUnmatched', { count: unmapped.length })}
            description={<Space wrap>{unmapped.map((attribute) => <Tag key={attribute.code}>{attribute.code}</Tag>)}</Space>}
          />
        )}
        {unmapped.length === 0 && mappings.length > 0 && (
          <Alert style={{ marginTop: 12 }} type="success" showIcon title={t('objectType.allMapped')} />
        )}
      </Card>

      <Card size="small" title={t('objectType.mappings')}>
        {mappings.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('objectType.noMappings')} />
        ) : (
          <Space orientation="vertical" style={{ width: '100%' }} size={12}>
            <MappingCanvas
              mappings={mappings}
              selectedId={selectedId}
              onSelect={(mapping) => setSelectedId(mapping.id)}
            />
            <Table<SemanticMapping>
              size="small"
              rowKey="id"
              dataSource={mappings}
              columns={columns}
              pagination={false}
              scroll={{ x: 900 }}
              onRow={(row) => ({ onClick: () => setSelectedId(row.id) })}
            />
            {selected && (
              <Card size="small" title={t('objectType.mappingEvidence')}>
                <Text style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
                  {selected.evidence || t('objectType.noEvidence')}
                </Text>
              </Card>
            )}
          </Space>
        )}
      </Card>
    </Space>
  );
};

export default ObjectMappingPanel;
