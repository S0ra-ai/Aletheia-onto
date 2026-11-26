import React, { useCallback, useEffect, useState } from 'react';
import { Button, Card, Empty, Space, Table, Tag, Tooltip, Typography, message } from 'antd';
import { EditOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';

import { ontologyApi, requestErrorMessage } from '../../api';
import { CONSTRAINT_KIND, CONSTRAINT_SOURCE, CONSTRAINT_STATUS, RULE_SEVERITY } from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import type { ConstraintItem, ConstraintList } from '../../types';

const { Text } = Typography;

const ConstraintsPanel: React.FC<{ ontologyId: number; scopeObjectCode?: string }> = ({
  ontologyId,
  scopeObjectCode,
}) => {
  const t = useT();
  const label = useLabel();
  const navigate = useNavigate();
  const [data, setData] = useState<ConstraintList | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await ontologyApi.listConstraints(ontologyId));
    } catch (error) {
      message.error(requestErrorMessage(error, t('constraints.loadFailed')));
    } finally {
      setLoading(false);
    }
  }, [ontologyId, t]);

  useEffect(() => { void load(); }, [load]);

  const visibleItems = (data?.items ?? []).filter(
    (item) => !scopeObjectCode || item.objectCode === scopeObjectCode,
  );

  const columns = [
    {
      title: t('constraints.source'),
      dataIndex: 'source',
      key: 'source',
      width: 96,
      render: (value: string) => <Tag color={value === 'rule' ? 'blue' : value === 'axiom' ? 'purple' : 'gold'}>{label(CONSTRAINT_SOURCE, value)}</Tag>,
    },
    { title: t('constraints.object'), dataIndex: 'objectCode', key: 'objectCode', width: 110 },
    {
      title: t('constraints.code'),
      dataIndex: 'code',
      key: 'code',
      width: 250,
      render: (value: string) => (
        <Tooltip title={value}>
          <Text code ellipsis style={{ display: 'block' }}>{value}</Text>
        </Tooltip>
      ),
    },
    {
      title: t('constraints.name'),
      dataIndex: 'name',
      key: 'name',
      width: 200,
      render: (value: string, row: ConstraintItem) => (
        <Space orientation="vertical" size={0}>
          <Text style={{ whiteSpace: 'normal', wordBreak: 'break-word' }}>{value}</Text>
          {row.description && (
            <Text type="secondary" style={{ fontSize: 12, whiteSpace: 'normal', wordBreak: 'break-word' }}>
              {row.description}
            </Text>
          )}
        </Space>
      ),
    },
    { title: t('constraints.kind'), dataIndex: 'kind', key: 'kind', width: 100, render: (value: string) => label(CONSTRAINT_KIND, value) },
    {
      title: t('constraints.expression'),
      dataIndex: 'expression',
      key: 'expression',
      width: 190,
      render: (value: string) => value
        ? <Text code style={{ whiteSpace: 'normal', wordBreak: 'break-all' }}>{value}</Text>
        : '—',
    },
    {
      title: t('constraints.severity'),
      dataIndex: 'severity',
      key: 'severity',
      width: 90,
      render: (value: string) => <Tag color={value === 'blocking' ? 'red' : value === 'warning' ? 'orange' : 'default'}>{label(RULE_SEVERITY, value)}</Tag>,
    },
    {
      title: t('constraints.status'),
      dataIndex: 'status',
      key: 'status',
      width: 90,
      render: (value: string) => <Tag>{label(CONSTRAINT_STATUS, value)}</Tag>,
    },
    {
      title: t('constraints.editWorkspace'),
      key: 'open',
      width: 60,
      render: (_: unknown, row: ConstraintItem) => (
        <Tooltip title={`${t('constraints.open')} · ${row.name}`}>
          <Button
            type="link"
            icon={<EditOutlined />}
            aria-label={`${t('constraints.open')} ${row.name}`}
            onClick={() => {
              if (row.source === 'axiom') navigate(`/ontology/${ontologyId}?tab=axioms`);
              else if (row.source === 'workflow') navigate(`/workflow?ontology=${ontologyId}`);
              else navigate(`/rules?ontology=${ontologyId}`);
            }}
          />
        </Tooltip>
      ),
    },
  ];

  return (
    <Card title={<Space>{t('constraints.title')}<Text type="secondary" style={{ fontSize: 12, fontWeight: 400 }}>{t('constraints.count', { count: visibleItems.length })}</Text></Space>}>
      <Typography.Paragraph type="secondary">{t('constraints.hint')}</Typography.Paragraph>
      <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>{t('constraints.sourceHint')}</Typography.Paragraph>
      {!loading && visibleItems.length === 0 ? (
        <Empty description={t('constraints.empty')} />
      ) : (
        <Table
          rowKey={(row) => `${row.source}-${row.id}`}
          size="small"
          loading={loading}
          dataSource={visibleItems}
          columns={columns}
          pagination={false}
          tableLayout="fixed"
          scroll={{ x: 1190 }}
        />
      )}
    </Card>
  );
};

export default ConstraintsPanel;
