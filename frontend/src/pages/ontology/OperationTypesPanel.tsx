import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Empty,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import { PlayCircleOutlined, PlusOutlined } from '@ant-design/icons';

import { ontologyApi, requestErrorMessage } from '../../api';
import { OPERATION_BINDING_STATUS, OPERATION_TYPE } from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import type {
  BusinessOperationType,
  MetricObject,
  OperationType,
  OperationTypeBinding,
  OperationTypeBindingList,
  OperationTypeInput,
  OperationTypeList,
  OperationTypePreflightResult,
} from '../../types';

const { Text } = Typography;

interface Props {
  ontologyId: number;
  editable: boolean;
  scopeObjectCode?: string;
  onChanged: () => Promise<void>;
}

const OperationTypesPanel: React.FC<Props> = ({ ontologyId, editable, scopeObjectCode, onChanged }) => {
  const t = useT();
  const label = useLabel();
  const [data, setData] = useState<OperationTypeList | null>(null);
  const [bindings, setBindings] = useState<OperationTypeBindingList | null>(null);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<OperationType | null>(null);
  const [saving, setSaving] = useState(false);
  const [preflightTarget, setPreflightTarget] = useState<OperationType | null>(null);
  const [preflightForm] = Form.useForm<Record<string, string>>();
  const [preflightResult, setPreflightResult] = useState<OperationTypePreflightResult | null>(null);
  const [preflightError, setPreflightError] = useState('');
  const [preflighting, setPreflighting] = useState(false);
  const [form] = Form.useForm<OperationTypeInput>();
  const objectCode = Form.useWatch('objectCode', form);
  const selectedObject = useMemo(
    () => data?.objects.find((item) => item.code === objectCode),
    [data?.objects, objectCode],
  );
  const attributes = selectedObject?.attributes ?? [];

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [operations, execution] = await Promise.all([
        ontologyApi.listOperationTypes(ontologyId),
        ontologyApi.listOperationBindings(ontologyId),
      ]);
      setData(operations);
      setBindings(execution);
    } catch (error) {
      message.error(requestErrorMessage(error, t('operations.loadFailed')));
    } finally {
      setLoading(false);
    }
  }, [ontologyId, t]);

  useEffect(() => { void load(); }, [load]);

  const bindingByOperation = useMemo(
    () => new Map((bindings?.items ?? []).map((item) => [item.id, item.binding])),
    [bindings?.items],
  );

  const bindingColor = (binding?: OperationTypeBinding) => {
    if (!binding) return 'default';
    if (binding.status === 'ready') return 'green';
    if (binding.status === 'review_required') return 'orange';
    if (binding.status === 'ambiguous' || binding.status === 'candidate') return 'gold';
    return 'red';
  };

  const beginPreflight = (row: OperationType) => {
    setPreflightTarget(row);
    setPreflightResult(null);
    setPreflightError('');
    preflightForm.resetFields();
    preflightForm.setFieldsValue({ instanceId: '' });
  };

  const runPreflight = async () => {
    if (!preflightTarget) return;
    let values: Record<string, string>;
    try {
      values = await preflightForm.validateFields();
    } catch {
      return;
    }
    setPreflighting(true);
    setPreflightError('');
    try {
      const inputValues: Record<string, unknown> = {};
      for (const code of preflightTarget.inputAttributes) {
        const value = values[`attribute.${code}`];
        if (value !== undefined && value !== '') inputValues[code] = value;
      }
      setPreflightResult(await ontologyApi.preflightOperationType(
        ontologyId,
        preflightTarget.id,
        { values: inputValues, instanceId: (values.instanceId || '').trim() },
      ));
    } catch (error) {
      setPreflightError(requestErrorMessage(error, t('operations.preflightFailed')));
    } finally {
      setPreflighting(false);
    }
  };

  const beginCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({
      objectCode: scopeObjectCode,
      operationType: 'action',
      inputAttributes: [],
      outputAttributes: [],
      requiresReview: false,
      enabled: true,
    });
    setOpen(true);
  };

  const beginEdit = (row: OperationType) => {
    setEditing(row);
    form.setFieldsValue({
      code: row.code,
      name: row.name,
      objectCode: row.objectCode,
      operationType: row.operationType,
      description: row.description,
      inputAttributes: row.inputAttributes,
      outputAttributes: row.outputAttributes,
      preconditionExpression: row.preconditionExpression,
      requiresReview: row.requiresReview,
      reviewRole: row.reviewRole,
      enabled: row.enabled,
    });
    setOpen(true);
  };

  const save = async (values: OperationTypeInput) => {
    setSaving(true);
    try {
      if (editing) {
        await ontologyApi.updateOperationType(ontologyId, editing.id, values);
        message.success(t('operations.updated', { name: values.name }));
      } else {
        await ontologyApi.createOperationType(ontologyId, values);
        message.success(t('operations.created', { name: values.name }));
      }
      setOpen(false);
      setEditing(null);
      form.resetFields();
      await load();
      await onChanged();
    } catch (error) {
      message.error(requestErrorMessage(error, t('operations.saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (row: OperationType) => {
    try {
      await ontologyApi.deleteOperationType(ontologyId, row.id);
      message.success(t('operations.deleted', { name: row.name }));
      await load();
      await onChanged();
    } catch (error) {
      message.error(requestErrorMessage(error, t('operations.deleteFailed')));
    }
  };

  const columns = [
    { title: t('operations.code'), dataIndex: 'code', key: 'code', render: (value: string) => <Text code>{value}</Text> },
    {
      title: t('operations.name'),
      dataIndex: 'name',
      key: 'name',
      render: (value: string, row: OperationType) => (
        <Space orientation="vertical" size={0}>
          <Text strong>{value}</Text>
          <Text type="secondary" style={{ fontSize: 12 }}>{row.objectCode}</Text>
        </Space>
      ),
    },
    {
      title: t('operations.operationType'),
      dataIndex: 'operationType',
      key: 'operationType',
      render: (value: BusinessOperationType) => <Tag color="blue">{label(OPERATION_TYPE, value)}</Tag>,
    },
    {
      title: t('operations.attributes'),
      key: 'attributes',
      render: (_: unknown, row: OperationType) => (
        <Space size={4} wrap>
          <Tag>{t('operations.inCount', { count: row.inputAttributes.length })}</Tag>
          <Tag>{t('operations.outCount', { count: row.outputAttributes.length })}</Tag>
        </Space>
      ),
    },
    {
      title: t('operations.review'),
      key: 'review',
      render: (_: unknown, row: OperationType) => (
        row.requiresReview ? <Tag color="orange">{row.reviewRole || t('operations.review')}</Tag> : <Text type="secondary">—</Text>
      ),
    },
    {
      title: t('operations.status'),
      dataIndex: 'enabled',
      key: 'enabled',
      render: (value: boolean) => <Tag color={value ? 'green' : 'default'}>{t(value ? 'operations.enabled' : 'operations.disabled')}</Tag>,
    },
    {
      title: t('operations.binding'),
      key: 'binding',
      width: 260,
      render: (_: unknown, row: OperationType) => {
        const binding = bindingByOperation.get(row.id);
        if (!binding) return <Text type="secondary">—</Text>;
        const title = binding.api
          ? `${binding.api.name} · ${t('operations.bindingEndpoint', { method: binding.api.method, path: binding.api.path })}`
          : t('operations.bindingNone');
        return (
          <Space orientation="vertical" size={0}>
            <Tooltip title={[...(binding.api ? [title] : []), ...binding.gaps].join(' · ')}>
              <Tag color={bindingColor(binding)}>{label(OPERATION_BINDING_STATUS, binding.status)}</Tag>
            </Tooltip>
            {binding.api ? (
              <Text code ellipsis={{ tooltip: `${binding.api.method} ${binding.api.path}` }} style={{ fontSize: 12 }}>
                {binding.api.method} {binding.api.path}
              </Text>
            ) : (
              <Text type="secondary" style={{ fontSize: 12 }}>{binding.gaps[0] ?? t('operations.bindingNone')}</Text>
            )}
          </Space>
        );
      },
    },
    {
      title: t('operations.updatedAt'),
      dataIndex: 'updatedAt',
      key: 'updatedAt',
    },
    {
      title: t('operations.preflight'),
      key: 'preflight',
      width: 110,
      render: (_: unknown, row: OperationType) => (
        <Button size="small" icon={<PlayCircleOutlined />} onClick={() => beginPreflight(row)}>
          {t('operations.preflight')}
        </Button>
      ),
    },
    ...(editable ? [{
      title: t('operations.actions'),
      key: 'actions',
      render: (_: unknown, row: OperationType) => (
        <Space>
          <Button type="link" onClick={() => beginEdit(row)}>{t('operations.edit')}</Button>
          <Popconfirm
            title={t('operations.deleteConfirm', { name: row.name })}
            okText={t('operations.delete')}
            cancelText={t('operations.cancel')}
            onConfirm={() => void remove(row)}
          >
            <Button type="link" danger>{t('operations.delete')}</Button>
          </Popconfirm>
        </Space>
      ),
    }] : []),
  ];
  const visibleItems = (data?.items ?? []).filter(
    (item) => !scopeObjectCode || item.objectCode === scopeObjectCode,
  );

  return (
    <Card
      title={t('operations.title')}
      extra={editable ? (
        <Button type="primary" icon={<PlusOutlined />} onClick={beginCreate}>{t('operations.newOperation')}</Button>
      ) : null}
    >
      <Typography.Paragraph type="secondary">{t('operations.hint')}</Typography.Paragraph>
      <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>{t('operations.bindingHint')}</Typography.Paragraph>
      <Table
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={visibleItems}
        columns={columns}
        pagination={false}
        locale={{
          emptyText: (
            <Empty description={t('operations.empty')}>
              {editable && (
                <Button type="primary" icon={<PlusOutlined />} onClick={beginCreate}>
                  {t('operations.newOperation')}
                </Button>
              )}
            </Empty>
          ),
        }}
      />

      <Modal
        open={open}
        title={editing ? t('operations.editTitle') : t('operations.createTitle')}
        onCancel={() => { setOpen(false); setEditing(null); form.resetFields(); }}
        onOk={() => form.submit()}
        okText={t('operations.save')}
        cancelText={t('operations.cancel')}
        confirmLoading={saving}
        width={760}
        forceRender
      >
        <Form form={form} layout="vertical" onFinish={save}>
          <Space size="large" style={{ width: '100%' }} align="start">
            <Form.Item
              name="code"
              label={t('operations.code')}
              style={{ width: 260 }}
              rules={[
                { required: true, message: t('operations.codeRequired') },
                { pattern: /^[A-Za-z_][A-Za-z0-9_]{0,63}$/, message: t('operations.codeRule') },
              ]}
            >
              <Input disabled={editing != null} maxLength={64} placeholder={t('operations.codePlaceholder')} />
            </Form.Item>
            <Form.Item
              name="name"
              label={t('operations.name')}
              style={{ width: 320 }}
              rules={[{ required: true, message: t('operations.nameRequired') }]}
            >
              <Input maxLength={255} placeholder={t('operations.namePlaceholder')} />
            </Form.Item>
          </Space>
          <Space size="large" style={{ width: '100%' }} align="start">
            <Form.Item
              name="objectCode"
              label={t('operations.object')}
              style={{ width: 300 }}
              rules={[{ required: true, message: t('operations.objectRequired') }]}
            >
              <Select
                showSearch
                optionFilterProp="label"
                options={(data?.objects ?? []).map((item: MetricObject) => ({
                  value: item.code,
                  label: `${item.name} · ${item.code}`,
                }))}
                onChange={() => form.setFieldsValue({ inputAttributes: [], outputAttributes: [] })}
              />
            </Form.Item>
            <Form.Item name="operationType" label={t('operations.operationType')} style={{ width: 220 }}>
              <Select options={(data?.operationTypes ?? []).map((value) => ({ value, label: label(OPERATION_TYPE, value) }))} />
            </Form.Item>
          </Space>
          <Form.Item name="inputAttributes" label={t('operations.inputAttributes')} tooltip={t('operations.attributesHint')}>
            <Select mode="multiple" allowClear options={attributes.map((item) => ({ value: item.code, label: `${item.name} · ${item.code}` }))} />
          </Form.Item>
          <Form.Item name="outputAttributes" label={t('operations.outputAttributes')} tooltip={t('operations.attributesHint')}>
            <Select mode="multiple" allowClear options={attributes.map((item) => ({ value: item.code, label: `${item.name} · ${item.code}` }))} />
          </Form.Item>
          <Form.Item name="preconditionExpression" label={t('operations.precondition')} tooltip={t('operations.preconditionHint')}>
            <Input.TextArea rows={2} maxLength={4000} placeholder="status == 'draft'" />
          </Form.Item>
          <Space size="large" wrap>
            <Form.Item name="requiresReview" label={t('operations.requiresReview')} valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item name="enabled" label={t('operations.enabled')} valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item name="reviewRole" label={t('operations.reviewRole')} style={{ width: 260 }}>
              <Input maxLength={100} placeholder={t('operations.reviewRolePlaceholder')} />
            </Form.Item>
          </Space>
          <Form.Item name="description" label={t('operations.description')}>
            <Input.TextArea rows={2} maxLength={4000} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        open={preflightTarget != null}
        title={t('operations.preflightTitle', { name: preflightTarget?.name ?? '' })}
        onCancel={() => { setPreflightTarget(null); setPreflightResult(null); setPreflightError(''); }}
        onOk={() => void runPreflight()}
        okText={t('operations.preflightRun')}
        cancelText={t('operations.cancel')}
        confirmLoading={preflighting}
        width={720}
        forceRender
      >
        <Alert type="info" showIcon title={t('operations.preflightHint')} style={{ marginBottom: 16 }} />
        <Form form={preflightForm} layout="vertical">
          <Form.Item name="instanceId" label={t('operations.preflightInstance')} extra={t('operations.preflightInstanceHint')}>
            <Input placeholder="1" maxLength={500} />
          </Form.Item>
          {(preflightTarget?.inputAttributes.length ?? 0) === 0 && (
            <Typography.Paragraph type="secondary">{t('operations.preflightNoInputs')}</Typography.Paragraph>
          )}
          {preflightTarget?.inputAttributes.map((code) => {
            const object = data?.objects.find((item) => item.code === preflightTarget.objectCode);
            const attribute = object?.attributes.find((item) => item.code === code);
            return (
              <Form.Item
                key={code}
                name={`attribute.${code}`}
                label={`${attribute?.name || code} · ${code}`}
              >
                <Input placeholder={attribute?.dataType || ''} />
              </Form.Item>
            );
          })}
        </Form>
        {preflightError && <Alert type="error" showIcon title={t('operations.preflightFailed')} description={preflightError} style={{ marginBottom: 16 }} />}
        {preflightResult && (
          <Space orientation="vertical" style={{ width: '100%' }} size={12}>
            <Alert
              type={preflightResult.executable ? 'success' : preflightResult.reviewRequired && preflightResult.preconditionSatisfied ? 'warning' : 'error'}
              showIcon
              title={preflightResult.reviewRequired && preflightResult.preconditionSatisfied
                ? t('operations.preflightReview', { role: preflightResult.reviewRole || t('operations.review') })
                : t(preflightResult.executable ? 'operations.preflightAllowed' : 'operations.preflightBlocked')}
              description={preflightResult.gaps.length > 0 ? preflightResult.gaps.join(' · ') : undefined}
            />
            <Descriptions size="small" column={2} bordered>
              <Descriptions.Item label={t('operations.preflightStatus')}>
                <Tag color={preflightResult.executable ? 'green' : 'red'}>
                  {t(preflightResult.executable ? 'operations.preflightExecutable' : 'operations.preflightNotExecutable')}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label={t('operations.preflightBinding')}>
                <Tag color={bindingColor(preflightResult.binding)}>
                  {label(OPERATION_BINDING_STATUS, preflightResult.binding.status)}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label={t('operations.precondition')} span={2}>
                {preflightResult.precondition
                  ? (preflightResult.preconditionSatisfied
                    ? t('operations.preflightSatisfied')
                    : t('operations.preflightUnsatisfied'))
                  : t('operations.preflightNoCondition')}
                {preflightResult.preconditionError && (
                  <Typography.Paragraph type="danger" style={{ margin: '8px 0 0' }}>
                    {t('operations.preflightError', { error: preflightResult.preconditionError })}
                  </Typography.Paragraph>
                )}
              </Descriptions.Item>
              {preflightResult.missingInputs.length > 0 && (
                <Descriptions.Item label={t('operations.inputAttributes')} span={2}>
                  {t('operations.preflightMissing', { fields: preflightResult.missingInputs.join(', ') })}
                </Descriptions.Item>
              )}
              {preflightResult.instanceError && (
                <Descriptions.Item label={t('operations.preflightInstance')} span={2}>
                  <Text type="danger">
                    {t('operations.preflightInstanceError', { error: preflightResult.instanceError })}
                  </Text>
                </Descriptions.Item>
              )}
              {preflightResult.unknownValues.length > 0 && (
                <Descriptions.Item label={t('operations.attributes')} span={2}>
                  {t('operations.preflightUnknown', { fields: preflightResult.unknownValues.join(', ') })}
                </Descriptions.Item>
              )}
            </Descriptions>
            {preflightResult.binding.api && (
              <Typography.Text code>
                {preflightResult.binding.api.method} {preflightResult.binding.api.path}
              </Typography.Text>
            )}
            {preflightResult.binding.status !== 'ready' && (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {t('operations.preflightNeedsBinding')}
              </Typography.Text>
            )}
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t('operations.preflightAudit')}</Typography.Text>
          </Space>
        )}
      </Modal>
    </Card>
  );
};

export default OperationTypesPanel;
