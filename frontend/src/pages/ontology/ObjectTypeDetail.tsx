import React, { useCallback, useContext, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Empty,
  Space,
  Spin,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import { ArrowLeftOutlined, ApartmentOutlined } from '@ant-design/icons';
import { useNavigate, useParams } from 'react-router-dom';

import { ontologyApi, requestErrorMessage } from '../../api';
import { AuthContext } from '../../auth/context';
import { CAPABILITIES } from '../../auth/session';
import { CARDINALITY, ONTOLOGY_STATUS, RELATION_KIND } from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import { useTabParam } from '../../hooks/useTabParam';
import type {
  BusinessAttribute,
  BusinessRelation,
  ModelCatalog,
  OntologyDetail,
} from '../../types';
import ModelEditor from './ModelEditor';
import OperationTypesPanel from './OperationTypesPanel';
import ConstraintsPanel from './ConstraintsPanel';
import GlossaryPanel from './GlossaryPanel';
import ObjectMappingPanel from './ObjectMappingPanel';

const { Title, Text } = Typography;

const ObjectTypeDetailPage: React.FC = () => {
  const { id, code } = useParams<{ id: string; code: string }>();
  const navigate = useNavigate();
  const t = useT();
  const label = useLabel();
  const auth = useContext(AuthContext);
  const [tab, setTab] = useTabParam('attributes');
  const [detail, setDetail] = useState<OntologyDetail | null>(null);
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const ontologyId = Number(id);

  const load = useCallback(async () => {
    if (!Number.isInteger(ontologyId) || ontologyId <= 0) {
      setError(t('objectType.notFound'));
      setLoading(false);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const [loaded, modelCatalog] = await Promise.all([
        ontologyApi.get(ontologyId),
        ontologyApi.modelCatalog(ontologyId).catch(() => null),
      ]);
      setDetail(loaded);
      setCatalog(modelCatalog);
    } catch (cause) {
      setError(requestErrorMessage(cause, t('objectType.loadFailed')));
    } finally {
      setLoading(false);
    }
  }, [ontologyId, t]);

  useEffect(() => { void load(); }, [load]);

  const object = useMemo(
    () => detail?.objects.find((item) => item.code === code) ?? null,
    [detail?.objects, code],
  );
  const attributes = useMemo(
    () => detail?.attributes.filter((item) => item.objectCode === code) ?? [],
    [detail?.attributes, code],
  );
  const relations = useMemo(
    () => detail?.relations.filter(
      (item) => item.sourceObjectId === object?.id || item.targetObjectId === object?.id,
    ) ?? [],
    [detail?.relations, object?.id],
  );
  const valueTypes = useMemo(
    () => new Map((detail?.valueTypes ?? []).map((valueType) => [valueType.code, valueType.name])),
    [detail?.valueTypes],
  );
  const objectNames = useMemo(
    () => new Map((detail?.objects ?? []).map((item) => [item.id, `${item.name} (${item.code})`])),
    [detail?.objects],
  );
  const sourceTable = catalog?.tables.find((item) => item.id === object?.sourceTableId);
  const editable = detail?.ontology.status === 'draft' && !!auth?.can(CAPABILITIES.write);

  if (loading) return <Spin size="large" style={{ display: 'block', margin: '100px auto' }} />;
  if (error) {
    return (
      <Alert
        type="error"
        showIcon
        title={error}
        action={<Button onClick={() => void load()}>{t('objectType.retry')}</Button>}
      />
    );
  }
  if (!detail || !object) {
    return <Empty description={t('objectType.notFound')} />;
  }

  const attributeColumns = [
    { title: t('ontology.code'), dataIndex: 'code', key: 'code', width: 180, render: (value: string) => <Text code>{value}</Text> },
    { title: t('ontology.name'), dataIndex: 'name', key: 'name', width: 180 },
    {
      title: t('ontology.dataType'),
      dataIndex: 'dataType',
      key: 'dataType',
      width: 160,
      render: (value: string, row: BusinessAttribute) => (
        <Space orientation="vertical" size={0}>
          <Tag>{value}</Tag>
          {row.valueTypeCode && (
            <Text type="secondary" style={{ fontSize: 12 }}>
              {t('objectType.valueType')}: {valueTypes.get(row.valueTypeCode) ?? row.valueTypeCode}
            </Text>
          )}
        </Space>
      ),
    },
    {
      title: t('objectType.sourceColumn'),
      dataIndex: 'sourceColumn',
      key: 'sourceColumn',
      width: 170,
      render: (value: string, row: BusinessAttribute) => row.derived
        ? <Tag color="purple">{t('objectType.derived')}</Tag>
        : (value ? <Text code>{value}</Text> : '—'),
    },
    {
      title: t('ontology.modelRequiredField'),
      dataIndex: 'required',
      key: 'required',
      width: 100,
      render: (value: boolean) => <Tag color={value ? 'blue' : 'default'}>{t(value ? 'objectType.required' : 'objectType.optional')}</Tag>,
    },
    ...(editable ? [{
      title: t('ontology.modelActions'),
      key: 'actions',
      width: 120,
      render: (_: unknown, row: BusinessAttribute) => row.derived
        ? <Text type="secondary">{t('ontology.modelDerivedHint')}</Text>
        : <ModelEditor kind="attributes" detail={detail} element={row} onChanged={load} />,
    }] : []),
  ];

  const relationColumns = [
    { title: t('ontology.name'), dataIndex: 'name', key: 'name', width: 180 },
    {
      title: t('objectType.direction'),
      key: 'direction',
      width: 90,
      render: (_: unknown, row: BusinessRelation) => row.sourceObjectId === object.id && row.targetObjectId === object.id
        ? <Tag>{t('objectType.self')}</Tag>
        : <Tag color={row.sourceObjectId === object.id ? 'blue' : 'purple'}>
          {t(row.sourceObjectId === object.id ? 'objectType.outgoing' : 'objectType.incoming')}
        </Tag>,
    },
    {
      title: t('objectType.sourceObject'),
      dataIndex: 'sourceObjectId',
      key: 'sourceObjectId',
      width: 200,
      render: (value: number) => objectNames.get(value) ?? value,
    },
    {
      title: t('objectType.targetObject'),
      dataIndex: 'targetObjectId',
      key: 'targetObjectId',
      width: 200,
      render: (value: number) => objectNames.get(value) ?? value,
    },
    { title: t('ontology.modelCardinality'), dataIndex: 'cardinality', key: 'cardinality', width: 120, render: (value: string) => label(CARDINALITY, value) },
    { title: t('ontology.type'), dataIndex: 'relationKind', key: 'relationKind', width: 120, render: (value: string) => <Tag>{label(RELATION_KIND, value)}</Tag> },
    { title: t('ontology.foreignKey'), dataIndex: 'sourceForeignKey', key: 'sourceForeignKey', width: 160, render: (value: string) => value ? <Text code>{value}</Text> : '—' },
    ...(editable ? [{
      title: t('ontology.modelActions'),
      key: 'actions',
      width: 120,
      render: (_: unknown, row: BusinessRelation) => (
        <ModelEditor kind="relations" detail={detail} element={row} onChanged={load} />
      ),
    }] : []),
  ];

  return (
    <Space orientation="vertical" style={{ width: '100%' }} size={16}>
      <Space wrap>
        <Button icon={<ArrowLeftOutlined />} onClick={() => navigate(`/ontology/${ontologyId}?tab=objects`)}>
          {t('objectType.back')}
        </Button>
        <Title level={3} style={{ margin: 0 }}>{object.name}</Title>
        <Tag>{object.code}</Tag>
        <Tag color={detail.ontology.status === 'published' ? 'green' : 'orange'}>
          {label(ONTOLOGY_STATUS, detail.ontology.status)}
        </Tag>
        <Button
          icon={<ApartmentOutlined />}
          onClick={() => navigate(`/ontology/${ontologyId}?tab=modelGraph`)}
        >
          {t('objectType.viewGraph')}
        </Button>
        {editable && <ModelEditor kind="objects" detail={detail} element={object} onChanged={load} />}
      </Space>

      <Card>
        <Descriptions column={3} size="small">
          <Descriptions.Item label={t('objectType.objectType')}>
            <Text strong>{object.name}</Text> <Text code>{object.code}</Text>
          </Descriptions.Item>
          <Descriptions.Item label={t('objectType.sourceTable')}>
            {object.sourceTable || '—'}
          </Descriptions.Item>
          <Descriptions.Item label={t('objectType.primaryKey')}>
            {sourceTable?.primaryKey ? <Text code>{sourceTable.primaryKey}</Text> : '—'}
          </Descriptions.Item>
          <Descriptions.Item label={t('objectType.description')} span={3}>
            {object.description || <Text type="secondary">{t('objectType.noDescription')}</Text>}
          </Descriptions.Item>
        </Descriptions>
      </Card>

      <Card>
        <Tabs
          activeKey={tab}
          onChange={setTab}
          items={[
            {
              key: 'attributes',
              label: `${t('objectType.attributes')} (${attributes.length})`,
              children: (
                <>
                  {editable && (
                    <ModelEditor
                      kind="attributes"
                      detail={detail}
                      defaults={{ objectId: object.id }}
                      triggerLabel={t('objectType.addAttribute')}
                      onChanged={load}
                    />
                  )}
                  <Table
                    rowKey="id"
                    size="small"
                    dataSource={attributes}
                    columns={attributeColumns}
                    pagination={false}
                    scroll={{ x: 950 }}
                    locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('objectType.noAttributes')} /> }}
                  />
                </>
              ),
            },
            {
              key: 'relations',
              label: `${t('objectType.relations')} (${relations.length})`,
              children: (
                <>
                  {editable && (
                    <ModelEditor
                      kind="relations"
                      detail={detail}
                      defaults={{ sourceObjectId: object.id }}
                      triggerLabel={t('objectType.addRelation')}
                      onChanged={load}
                    />
                  )}
                  <Table
                    rowKey="id"
                    size="small"
                    dataSource={relations}
                    columns={relationColumns}
                    pagination={false}
                    scroll={{ x: 1100 }}
                    locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('objectType.noRelations')} /> }}
                  />
                </>
              ),
            },
            {
              key: 'operations',
              label: t('objectType.operations'),
              children: (
                <OperationTypesPanel
                  ontologyId={ontologyId}
                  editable={editable}
                  scopeObjectCode={object.code}
                  onChanged={load}
                />
              ),
            },
            {
              key: 'constraints',
              label: t('objectType.constraints'),
              children: <ConstraintsPanel ontologyId={ontologyId} scopeObjectCode={object.code} />,
            },
            {
              key: 'glossary',
              label: t('objectType.glossary'),
              children: <GlossaryPanel ontologyId={ontologyId} lockedObjectCode={object.code} />,
            },
            {
              key: 'mappings',
              label: t('objectType.mappings'),
              children: (
                <ObjectMappingPanel
                  detail={detail}
                  object={object}
                  editable={editable}
                  onChanged={load}
                />
              ),
            },
          ]}
        />
      </Card>
    </Space>
  );
};

export default ObjectTypeDetailPage;
