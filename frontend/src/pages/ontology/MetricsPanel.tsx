import React, { useCallback, useContext, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Dropdown,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import { InfoCircleOutlined, MoreOutlined, PlusOutlined } from '@ant-design/icons';

import { ontologyApi, requestErrorMessage } from '../../api';
import { AuthContext } from '../../auth/context';
import { CAPABILITIES } from '../../auth/session';
import { METRIC_AGGREGATION, METRIC_STATUS } from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import type { Metric, MetricInput, MetricList, MetricObject } from '../../types';

const { Text } = Typography;

type LifecycleAction = 'certify' | 'deprecate' | 'restore';

interface Props {
  ontologyId: number;
  ontologyStatus: string;
  editable: boolean;
  onChanged: () => Promise<void>;
}

const statusColor = (status: string): string => (
  status === 'certified' ? 'green' : status === 'deprecated' ? 'default' : 'gold'
);

const MetricsPanel: React.FC<Props> = ({ ontologyId, ontologyStatus, editable, onChanged }) => {
  const t = useT();
  const label = useLabel();
  const auth = useContext(AuthContext);
  const canWrite = !!auth?.can(CAPABILITIES.write);
  const canReview = !!auth?.can(CAPABILITIES.review);
  const ontologyOpen = ontologyStatus !== 'deprecated';

  const [data, setData] = useState<MetricList | null>(null);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<Metric | null>(null);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm<MetricInput>();
  const [objectFilter, setObjectFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [lifecycle, setLifecycle] = useState<{ action: LifecycleAction; metric: Metric } | null>(null);
  const [lifecycleNote, setLifecycleNote] = useState('');
  const [lifecycleBusy, setLifecycleBusy] = useState(false);

  const objectCode = Form.useWatch('objectCode', form);
  const aggregation = Form.useWatch('aggregation', form);
  const measure = Form.useWatch('measureAttributeCode', form);
  const dimensions = Form.useWatch('dimensions', form);
  const filterExpression = Form.useWatch('filterExpression', form);

  const selectedObject = useMemo(
    () => data?.objects.find((item) => item.code === objectCode),
    [data?.objects, objectCode],
  );
  const attributes = selectedObject?.attributes ?? [];

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await ontologyApi.listMetrics(ontologyId, {
        objectCode: objectFilter || undefined,
        status: statusFilter || undefined,
      }));
    } catch (error) {
      message.error(requestErrorMessage(error, t('metrics.loadFailed')));
    } finally {
      setLoading(false);
    }
  }, [objectFilter, ontologyId, statusFilter, t]);

  useEffect(() => {
    void load();
  }, [load]);

  const beginCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({
      aggregation: 'count',
      dimensions: [],
      filterExpression: '',
    });
    setOpen(true);
  };

  const beginEdit = (row: Metric) => {
    setEditing(row);
    form.setFieldsValue({
      code: row.code,
      name: row.name,
      objectCode: row.objectCode,
      aggregation: row.aggregation,
      measureAttributeCode: row.measureAttributeCode,
      dimensions: row.dimensions,
      filterExpression: row.filterExpression,
      description: row.description,
    });
    setOpen(true);
  };

  const save = async (values: MetricInput) => {
    setSaving(true);
    try {
      if (editing) {
        await ontologyApi.updateMetric(ontologyId, editing.id, values);
        message.success(t('metrics.updated', { name: values.name }));
      } else {
        await ontologyApi.createMetric(ontologyId, values);
        message.success(t('metrics.created', { name: values.name }));
      }
      setOpen(false);
      setEditing(null);
      form.resetFields();
      await load();
      await onChanged();
    } catch (error) {
      message.error(requestErrorMessage(error, t('metrics.saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (row: Metric) => {
    try {
      await ontologyApi.deleteMetric(ontologyId, row.id);
      message.success(t('metrics.deleted', { name: row.name }));
      await load();
      await onChanged();
    } catch (error) {
      message.error(requestErrorMessage(error, t('metrics.deleteFailed')));
    }
  };

  const confirmRemove = (row: Metric) => {
    Modal.confirm({
      title: t('metrics.deleteConfirm', { name: row.name }),
      content: t('metrics.deleteHint'),
      okText: t('metrics.delete'),
      cancelText: t('metrics.cancel'),
      okButtonProps: { danger: true },
      onOk: () => remove(row),
    });
  };

  const beginLifecycle = (action: LifecycleAction, metric: Metric) => {
    setLifecycle({ action, metric });
    setLifecycleNote('');
  };

  const runLifecycle = async () => {
    if (!lifecycle) return;
    setLifecycleBusy(true);
    try {
      const { action, metric } = lifecycle;
      if (action === 'certify') {
        await ontologyApi.certifyMetric(ontologyId, metric.id, lifecycleNote);
        message.success(t('metrics.certified', { name: metric.name }));
      } else if (action === 'deprecate') {
        await ontologyApi.deprecateMetric(ontologyId, metric.id, lifecycleNote);
        message.success(t('metrics.deprecated', { name: metric.name }));
      } else {
        await ontologyApi.restoreMetric(ontologyId, metric.id, lifecycleNote);
        message.success(t('metrics.restored', { name: metric.name }));
      }
      setLifecycle(null);
      setLifecycleNote('');
      await load();
      await onChanged();
    } catch (error) {
      message.error(requestErrorMessage(error, t('metrics.lifecycleFailed')));
    } finally {
      setLifecycleBusy(false);
    }
  };

  const objectName = (code: string) => (
    data?.objects.find((item) => item.code === code)?.name || t('metrics.unknownObject')
  );

  const formulaLines = (row: Metric): string => {
    const head = row.aggregation === 'count'
      ? 'COUNT(*)'
      : row.aggregation === 'count_distinct'
        ? `COUNT(DISTINCT ${row.objectCode}.${row.measureAttributeCode})`
        : `${row.aggregation.toUpperCase()}(${row.objectCode}.${row.measureAttributeCode})`;
    const lines = [head];
    if (row.dimensions.length) {
      lines.push(`BY ${row.dimensions.map((value) => `${row.objectCode}.${value}`).join(', ')}`);
    }
    if (row.filterExpression.trim()) lines.push(`WHERE ${row.filterExpression.trim()}`);
    return lines.join('\n');
  };

  const measureChoices = attributes.filter((attribute) => {
    if (aggregation === 'sum' || aggregation === 'avg') {
      return attribute.dataType === 'integer' || attribute.dataType === 'number';
    }
    if (aggregation === 'min' || aggregation === 'max') {
      return ['integer', 'number', 'date', 'datetime'].includes(attribute.dataType);
    }
    return true;
  });

  const preview = useMemo(() => {
    if (!objectCode) return '';
    if (aggregation === 'count') {
      let body = 'COUNT(*)';
      if (dimensions?.length) body += ` BY ${dimensions.map((value) => `${objectCode}.${value}`).join(', ')}`;
      if (filterExpression?.trim()) body += ` WHERE ${filterExpression.trim()}`;
      return body;
    }
    if (!measure) return '';
    const head = aggregation === 'count_distinct'
      ? `COUNT(DISTINCT ${objectCode}.${measure})`
      : `${String(aggregation).toUpperCase()}(${objectCode}.${measure})`;
    let body = head;
    if (dimensions?.length) body += ` BY ${dimensions.map((value) => `${objectCode}.${value}`).join(', ')}`;
    if (filterExpression?.trim()) body += ` WHERE ${filterExpression.trim()}`;
    return body;
  }, [aggregation, dimensions, filterExpression, measure, objectCode]);

  const canAct = editable || (ontologyOpen && (canWrite || canReview));
  // Keep the table inside a 1600px viewport while still leaving a horizontal scroller on
  // narrower screens. A scrollbar at 1600 is not a feature; at 1280 it is the honest fallback.
  const width = canAct ? 1120 : 860;
  const columns = [
    {
      title: t('metrics.code'),
      dataIndex: 'code',
      key: 'code',
      align: 'left' as const,
      width: 200,
      render: (value: string) => (
        <Text code style={{ whiteSpace: 'nowrap' }}>{value}</Text>
      ),
    },
    {
      title: t('metrics.name'),
      dataIndex: 'name',
      key: 'name',
      align: 'left' as const,
      width: 150,
      render: (value: string, row: Metric) => (
        <Space orientation="vertical" size={0}>
          <Text strong>{value}</Text>
          <Text type="secondary" style={{ fontSize: 12 }}>{objectName(row.objectCode)}</Text>
        </Space>
      ),
    },
    {
      title: t('metrics.formula'),
      dataIndex: 'formula',
      key: 'formula',
      align: 'left' as const,
      render: (value: string, row: Metric) => (
        <Tooltip title={value}>
          <Text code style={{ display: 'block', whiteSpace: 'pre-wrap', lineHeight: 1.55, fontSize: 12 }}>
            {formulaLines(row)}
          </Text>
        </Tooltip>
      ),
    },
    {
      title: t('metrics.status'),
      dataIndex: 'status',
      key: 'status',
      align: 'left' as const,
      width: 96,
      render: (value: string) => (
        <Tag color={statusColor(value)}>{label(METRIC_STATUS, value)}</Tag>
      ),
    },
    {
      title: t('metrics.certificationNote'),
      key: 'certification',
      align: 'left' as const,
      width: 160,
      render: (_: unknown, row: Metric) => (
        row.status === 'certified' || row.certifiedBy ? (
          <Space orientation="vertical" size={0}>
            <Space size={4}>
              <Text>{row.certifiedBy || '—'}</Text>
              {row.certificationNote && (
                <Tooltip title={row.certificationNote}>
                  <InfoCircleOutlined style={{ color: 'rgba(0,0,0,0.45)' }} />
                </Tooltip>
              )}
            </Space>
            <Text type="secondary" style={{ fontSize: 12 }}>{row.certifiedAt || '—'}</Text>
          </Space>
        ) : <Text type="secondary">{t('metrics.noCertification')}</Text>
      ),
    },
    ...(canAct ? [{
      title: t('metrics.actions'),
      key: 'actions',
      align: 'left' as const,
      width: 150,
      render: (_: unknown, row: Metric) => {
        const items = [
          ...(editable && row.status !== 'deprecated'
            ? [{ key: 'edit', label: t('metrics.edit'), onClick: () => beginEdit(row) }]
            : []),
          ...(ontologyOpen && canReview && row.status === 'draft'
            ? [{ key: 'certify', label: t('metrics.certify'), onClick: () => beginLifecycle('certify', row) }]
            : []),
          ...(ontologyOpen && canReview && row.status !== 'deprecated'
            ? [{ key: 'deprecate', label: t('metrics.deprecate'), onClick: () => beginLifecycle('deprecate', row) }]
            : []),
          ...(ontologyOpen && canReview && row.status === 'deprecated'
            ? [{ key: 'restore', label: t('metrics.restore'), onClick: () => beginLifecycle('restore', row) }]
            : []),
          ...(editable && row.status === 'draft'
            ? [
                { type: 'divider' as const },
                { key: 'delete', label: t('metrics.delete'), danger: true, onClick: () => confirmRemove(row) },
              ]
            : []),
        ];
        if (!items.length) return <Text type="secondary">—</Text>;
        return (
          <Dropdown menu={{ items }} trigger={['click']}>
            <Button type="link" size="small" icon={<MoreOutlined />}>
              {t('metrics.actions')}
            </Button>
          </Dropdown>
        );
      },
    }] : []),
  ];

  const totals = useMemo(() => {
    const items = data?.items ?? [];
    return {
      total: items.length,
      certified: items.filter((item) => item.status === 'certified').length,
      draft: items.filter((item) => item.status === 'draft').length,
    };
  }, [data?.items]);

  const lifecycleTitle = lifecycle
    ? t(`metrics.${lifecycle.action}Title`, { name: lifecycle.metric.name })
    : '';
  const lifecycleHelp = lifecycle
    ? t(`metrics.${lifecycle.action}Help`)
    : '';

  return (
    <Card
      title={(
        <Space size={12} wrap>
          <span>{t('metrics.title')}</span>
          <Text type="secondary" style={{ fontSize: 12, fontWeight: 400 }}>
            {t('metrics.countTotal', { count: totals.total })}
            {' · '}
            {t('metrics.countCertified', { count: totals.certified })}
            {' · '}
            {t('metrics.countDraft', { count: totals.draft })}
          </Text>
        </Space>
      )}
      extra={editable ? (
        <Button type="primary" icon={<PlusOutlined />} onClick={beginCreate}>
          {t('metrics.newMetric')}
        </Button>
      ) : null}
    >
      <Typography.Paragraph type="secondary" style={{ marginBottom: 16 }}>{t('metrics.hint')}</Typography.Paragraph>
      <Space wrap style={{ marginBottom: 16 }}>
        <Select
          allowClear
          style={{ width: 220 }}
          placeholder={t('metrics.filterObject')}
          value={objectFilter || undefined}
          onChange={(value) => setObjectFilter(value ?? '')}
          options={(data?.objects ?? []).map((item) => ({ value: item.code, label: `${item.name} · ${item.code}` }))}
        />
        <Select
          allowClear
          style={{ width: 180 }}
          placeholder={t('metrics.filterStatus')}
          value={statusFilter || undefined}
          onChange={(value) => setStatusFilter(value ?? '')}
          options={(data?.statuses ?? []).map((value) => ({ value, label: label(METRIC_STATUS, value) }))}
        />
      </Space>

      {!loading && (data?.items.length ?? 0) === 0 ? (
        <Empty description={t('metrics.empty')}>
          {editable && <Button type="primary" icon={<PlusOutlined />} onClick={beginCreate}>{t('metrics.newMetric')}</Button>}
        </Empty>
      ) : (
        <Table
          rowKey="id"
          size="small"
          loading={loading}
          dataSource={data?.items ?? []}
          columns={columns}
          scroll={{ x: width }}
          pagination={false}
        />
      )}

      <Modal
        open={open}
        title={editing ? t('metrics.editTitle') : t('metrics.createTitle')}
        onCancel={() => { setOpen(false); setEditing(null); form.resetFields(); }}
        onOk={() => form.submit()}
        okText={t('metrics.save')}
        cancelText={t('metrics.cancel')}
        confirmLoading={saving}
        width={760}
        forceRender
      >
        <Form form={form} name="metric-definition" layout="vertical" onFinish={save}>
          {editing?.status === 'certified' && (
            <Alert type="warning" showIcon style={{ marginBottom: 16 }} title={t('metrics.certificationReset')} />
          )}
          <Space size="large" style={{ width: '100%' }} align="start">
            <Form.Item
              name="code"
              label={t('metrics.code')}
              style={{ width: 260 }}
              rules={[
                { required: true, message: t('metrics.codeRequired') },
                { pattern: /^[A-Za-z_][A-Za-z0-9_]{0,63}$/, message: t('metrics.codeRule') },
              ]}
            >
              <Input disabled={editing != null} maxLength={64} placeholder={t('metrics.codePlaceholder')} />
            </Form.Item>
            <Form.Item
              name="name"
              label={t('metrics.name')}
              style={{ width: 320 }}
              rules={[{ required: true, message: t('metrics.nameRequired') }]}
            >
              <Input maxLength={255} placeholder={t('metrics.namePlaceholder')} />
            </Form.Item>
          </Space>

          <Space size="large" style={{ width: '100%' }} align="start">
            <Form.Item
              name="objectCode"
              label={t('metrics.object')}
              style={{ width: 260 }}
              rules={[{ required: true, message: t('metrics.objectRequired') }]}
            >
              <Select
                showSearch
                optionFilterProp="label"
                options={(data?.objects ?? []).map((item: MetricObject) => ({
                  value: item.code,
                  label: `${item.name} · ${item.code}`,
                }))}
                onChange={() => form.setFieldsValue({ measureAttributeCode: '', dimensions: [] })}
              />
            </Form.Item>
            <Form.Item name="aggregation" label={t('metrics.aggregation')} style={{ width: 200 }}>
              <Select
                options={(data?.aggregations ?? []).map((value) => ({
                  value,
                  label: label(METRIC_AGGREGATION, value),
                }))}
                onChange={(value) => {
                  if (value === 'count') form.setFieldsValue({ measureAttributeCode: '' });
                }}
              />
            </Form.Item>
            <Form.Item
              name="measureAttributeCode"
              label={t('metrics.measure')}
              tooltip={t('metrics.measureHint')}
              style={{ width: 220 }}
              rules={aggregation !== 'count' ? [{ required: true, message: t('metrics.measureRequired') }] : []}
            >
              <Select
                allowClear
                disabled={aggregation === 'count'}
                options={measureChoices.map((attribute) => ({
                  value: attribute.code,
                  label: `${attribute.name} · ${attribute.code}${attribute.unit ? ` (${attribute.unit})` : ''}`,
                }))}
              />
            </Form.Item>
          </Space>

          <Form.Item name="dimensions" label={t('metrics.dimensions')} tooltip={t('metrics.dimensionsHint')}>
            <Select
              mode="multiple"
              allowClear
              options={attributes.map((attribute) => ({
                value: attribute.code,
                label: `${attribute.name} · ${attribute.code}`,
              }))}
            />
          </Form.Item>
          <Form.Item name="filterExpression" label={t('metrics.filter')} tooltip={t('metrics.filterHint')}>
            <Input.TextArea rows={2} maxLength={4000} placeholder="status == 'active' and amount > 0" />
          </Form.Item>
          <Form.Item label={t('metrics.formula')}>
            <Input readOnly value={preview} placeholder="—" />
          </Form.Item>
          <Form.Item name="description" label={t('metrics.description')}>
            <Input.TextArea rows={2} maxLength={4000} placeholder={t('metrics.descriptionPlaceholder')} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        open={lifecycle != null}
        title={lifecycleTitle}
        onCancel={() => { setLifecycle(null); setLifecycleNote(''); }}
        onOk={() => void runLifecycle()}
        okText={lifecycle ? t(`metrics.${lifecycle.action}`) : ''}
        cancelText={t('metrics.cancel')}
        confirmLoading={lifecycleBusy}
        okButtonProps={{ danger: lifecycle?.action === 'deprecate' }}
      >
        <Typography.Paragraph type="secondary">{lifecycleHelp}</Typography.Paragraph>
        <Input.TextArea
          rows={3}
          value={lifecycleNote}
          onChange={(event) => setLifecycleNote(event.target.value)}
          maxLength={4000}
          placeholder={t('metrics.notePlaceholder')}
        />
      </Modal>
    </Card>
  );
};

export default MetricsPanel;
