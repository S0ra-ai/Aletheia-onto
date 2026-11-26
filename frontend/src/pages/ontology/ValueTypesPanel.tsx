import React, { useCallback, useEffect, useState } from 'react';
import {
  Button,
  Card,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import { PlusOutlined } from '@ant-design/icons';

import { ontologyApi, requestErrorMessage } from '../../api';
import { VALUE_TYPE_STATUS } from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import type { ValueType, ValueTypeInput, ValueTypeList } from '../../types';

const { Text } = Typography;

interface Props {
  ontologyId: number;
  editable: boolean;
  onChanged: () => Promise<void>;
}

const ValueTypesPanel: React.FC<Props> = ({ ontologyId, editable, onChanged }) => {
  const t = useT();
  const label = useLabel();
  const [data, setData] = useState<ValueTypeList | null>(null);
  const [loading, setLoading] = useState(false);
  const [editing, setEditing] = useState<ValueType | null>(null);
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm<ValueTypeInput>();
  const baseType = Form.useWatch('baseType', form);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await ontologyApi.listValueTypes(ontologyId));
    } catch (error) {
      message.error(requestErrorMessage(error, t('valueTypes.loadFailed')));
    } finally {
      setLoading(false);
    }
  }, [ontologyId, t]);

  useEffect(() => {
    void load();
  }, [load]);

  const beginCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({
      baseType: 'string',
      enumValues: [],
      status: 'active',
    });
    setOpen(true);
  };

  const beginEdit = (row: ValueType) => {
    setEditing(row);
    form.setFieldsValue({
      code: row.code,
      name: row.name,
      baseType: row.baseType,
      description: row.description,
      exampleValue: row.exampleValue,
      enumValues: row.enumValues,
      pattern: row.pattern,
      minValue: row.minValue,
      maxValue: row.maxValue,
      minLength: row.minLength,
      maxLength: row.maxLength,
      status: row.status,
    });
    setOpen(true);
  };

  const save = async (values: ValueTypeInput) => {
    setSaving(true);
    try {
      if (editing) {
        await ontologyApi.updateValueType(ontologyId, editing.id, values);
        message.success(t('valueTypes.updated', { name: values.name }));
      } else {
        await ontologyApi.createValueType(ontologyId, values);
        message.success(t('valueTypes.created', { name: values.name }));
      }
      setOpen(false);
      setEditing(null);
      form.resetFields();
      await load();
      await onChanged();
    } catch (error) {
      message.error(requestErrorMessage(error, t('valueTypes.saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (row: ValueType) => {
    try {
      await ontologyApi.deleteValueType(ontologyId, row.id);
      message.success(t('valueTypes.deleted', { name: row.name }));
      await load();
      await onChanged();
    } catch (error) {
      message.error(requestErrorMessage(error, t('valueTypes.deleteFailed')));
    }
  };

  const constraintSummary = (row: ValueType) => {
    const parts: string[] = [];
    if (row.enumValues.length) parts.push(t('valueTypes.enumCount', { count: row.enumValues.length }));
    if (row.pattern) parts.push(t('valueTypes.patternTag'));
    if (row.minValue != null || row.maxValue != null) {
      parts.push(`${row.minValue ?? '−∞'}..${row.maxValue ?? '+∞'}`);
    }
    if (row.minLength != null || row.maxLength != null) {
      parts.push(t('valueTypes.lengthTag', { min: row.minLength ?? 0, max: row.maxLength ?? '∞' }));
    }
    return parts.length ? parts.map((part) => <Tag key={part}>{part}</Tag>) : <Text type="secondary">—</Text>;
  };

  const columns = [
    { title: t('valueTypes.code'), dataIndex: 'code', key: 'code', render: (value: string) => <Text code>{value}</Text> },
    { title: t('valueTypes.name'), dataIndex: 'name', key: 'name' },
    {
      title: t('valueTypes.baseType'),
      dataIndex: 'baseType',
      key: 'baseType',
      render: (value: string) => <Tag color="blue">{value}</Tag>,
    },
    { title: t('valueTypes.constraints'), key: 'constraints', render: (_: unknown, row: ValueType) => <Space wrap>{constraintSummary(row)}</Space> },
    { title: t('valueTypes.usage'), dataIndex: 'usageCount', key: 'usageCount' },
    {
      title: t('valueTypes.status'),
      dataIndex: 'status',
      key: 'status',
      render: (value: string) => <Tag color={value === 'active' ? 'green' : 'default'}>{label(VALUE_TYPE_STATUS, value)}</Tag>,
    },
    { title: t('valueTypes.updatedAt'), dataIndex: 'updatedAt', key: 'updatedAt' },
    ...(editable ? [{
      title: t('valueTypes.actions'),
      key: 'actions',
      render: (_: unknown, row: ValueType) => (
        <Space>
          <Button type="link" onClick={() => beginEdit(row)}>{t('valueTypes.edit')}</Button>
          <Popconfirm
            title={t('valueTypes.deleteConfirm', { name: row.name })}
            description={row.usageCount > 0
              ? t('valueTypes.inUseHint', { count: row.usageCount })
              : undefined}
            okText={t('valueTypes.delete')}
            okButtonProps={{ danger: true }}
            onConfirm={() => void remove(row)}
          >
            <Button type="link" danger>{t('valueTypes.delete')}</Button>
          </Popconfirm>
        </Space>
      ),
    }] : []),
  ];

  const textual = baseType === 'string' || baseType === 'text';
  const numeric = baseType === 'integer' || baseType === 'number';

  return (
    <Card
      title={t('valueTypes.title')}
      extra={editable ? (
        <Button type="primary" icon={<PlusOutlined />} onClick={beginCreate}>
          {t('valueTypes.newValueType')}
        </Button>
      ) : null}
    >
      <Typography.Paragraph type="secondary">{t('valueTypes.hint')}</Typography.Paragraph>
      {!loading && (data?.items.length ?? 0) === 0 ? (
        <Empty description={t('valueTypes.empty')}>
          {editable && <Button type="primary" icon={<PlusOutlined />} onClick={beginCreate}>{t('valueTypes.newValueType')}</Button>}
        </Empty>
      ) : (
        <Table rowKey="id" size="small" loading={loading} dataSource={data?.items ?? []} columns={columns} pagination={false} />
      )}

      <Modal
        open={open}
        title={editing ? t('valueTypes.editTitle') : t('valueTypes.createTitle')}
        onCancel={() => { setOpen(false); setEditing(null); form.resetFields(); }}
        onOk={() => form.submit()}
        okText={t('valueTypes.save')}
        cancelText={t('valueTypes.cancel')}
        confirmLoading={saving}
        width={620}
        forceRender
      >
        <Form form={form} name="value-type" layout="vertical" onFinish={save}>
          <Form.Item
            name="code"
            label={t('valueTypes.code')}
            rules={[
              { required: true, message: t('valueTypes.codeRequired') },
              { pattern: /^[A-Za-z_][A-Za-z0-9_]{0,63}$/, message: t('valueTypes.codeRule') },
            ]}
          >
            <Input disabled={editing != null} maxLength={64} placeholder={t('valueTypes.codePlaceholder')} />
          </Form.Item>
          <Form.Item name="name" label={t('valueTypes.name')} rules={[{ required: true, message: t('valueTypes.nameRequired') }]}>
            <Input maxLength={255} placeholder={t('valueTypes.namePlaceholder')} />
          </Form.Item>
          <Form.Item name="baseType" label={t('valueTypes.baseType')} rules={[{ required: true }]}>
            <Select options={(data?.baseTypes ?? []).map((value) => ({ value, label: value }))} />
          </Form.Item>
          {textual && (
            <>
              <Form.Item name="enumValues" label={t('valueTypes.enumValues')} tooltip={t('valueTypes.enumHint')}>
                <Select mode="tags" tokenSeparators={[',', '，']} placeholder={t('valueTypes.enumPlaceholder')} />
              </Form.Item>
              <Form.Item name="pattern" label={t('valueTypes.pattern')} tooltip={t('valueTypes.patternHint')}>
                <Input maxLength={500} placeholder="^[0-9]{11}$" />
              </Form.Item>
              <Space size="large">
                <Form.Item name="minLength" label={t('valueTypes.minLength')}><InputNumber min={0} max={100000} /></Form.Item>
                <Form.Item name="maxLength" label={t('valueTypes.maxLength')}><InputNumber min={0} max={100000} /></Form.Item>
              </Space>
            </>
          )}
          {numeric && (
            <Space size="large">
              <Form.Item name="minValue" label={t('valueTypes.minValue')}><InputNumber /></Form.Item>
              <Form.Item name="maxValue" label={t('valueTypes.maxValue')}><InputNumber /></Form.Item>
            </Space>
          )}
          <Space size="large">
            <Form.Item name="exampleValue" label={t('valueTypes.example')}><Input maxLength={200} /></Form.Item>
            <Form.Item name="status" label={t('valueTypes.status')}>
              <Select
                style={{ width: 160 }}
                options={Object.keys(VALUE_TYPE_STATUS).map((value) => ({ value, label: label(VALUE_TYPE_STATUS, value) }))}
              />
            </Form.Item>
          </Space>
          <Form.Item name="description" label={t('valueTypes.description')}>
            <Input.TextArea rows={2} maxLength={4000} placeholder={t('valueTypes.descriptionPlaceholder')} />
          </Form.Item>
        </Form>
      </Modal>
    </Card>
  );
};

export default ValueTypesPanel;
