import React, { useCallback, useContext, useEffect, useState } from 'react';
import {
  Alert,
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
import { AuthContext } from '../../auth/context';
import { CAPABILITIES } from '../../auth/session';
import { GLOSSARY_KIND, GLOSSARY_STATUS } from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import type { GlossaryList, GlossaryPreview, GlossaryTerm } from '../../types';

const { Text } = Typography;

interface Props {
  ontologyId: number;
  lockedObjectCode?: string;
}

/**
 * Business wording for the objects in this ontology.
 *
 * The panel previews the same matcher the question-answering path uses, so a term that
 * "looks right" in the table is not accepted on faith: the reader can type the sentence a
 * colleague would actually ask, and see which object — and which matching route — won.
 */
const GlossaryPanel: React.FC<Props> = ({ ontologyId, lockedObjectCode }) => {
  const auth = useContext(AuthContext);
  const label = useLabel();
  const t = useT();
  const canWrite = !!auth?.can(CAPABILITIES.write);
  const [data, setData] = useState<GlossaryList | null>(null);
  const [loading, setLoading] = useState(false);
  const [objectCode, setObjectCode] = useState(lockedObjectCode ?? '');
  const [status, setStatus] = useState('');
  const [query, setQuery] = useState('');
  const [preview, setPreview] = useState<GlossaryPreview | null>(null);
  const [editing, setEditing] = useState<GlossaryTerm | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm();

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await ontologyApi.getGlossary(ontologyId, {
        objectCode: objectCode || undefined,
        status: status || undefined,
      }));
    } catch (error) {
      message.error(requestErrorMessage(error, t('glossary.loadFailed')));
    } finally {
      setLoading(false);
    }
  }, [ontologyId, objectCode, status, t]);

  useEffect(() => {
    setObjectCode(lockedObjectCode ?? '');
  }, [lockedObjectCode]);

  useEffect(() => {
    void load();
  }, [load]);

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({
      objectCode: lockedObjectCode ?? data?.objects[0]?.code,
      kind: 'synonym',
      weight: 100,
      status: 'active',
    });
    setModalOpen(true);
  };

  const openEdit = (row: GlossaryTerm) => {
    setEditing(row);
    form.setFieldsValue(row);
    setModalOpen(true);
  };

  const save = async (values: {
    objectCode: string; term: string; kind: string; weight: number; status: string; note?: string;
  }) => {
    setSaving(true);
    try {
      if (editing) {
        await ontologyApi.updateGlossaryTerm(ontologyId, editing.id, {
          term: values.term,
          kind: values.kind,
          weight: values.weight,
          status: values.status,
          note: values.note,
        });
        message.success(t('glossary.updated', { term: values.term }));
      } else {
        await ontologyApi.createGlossaryTerm(ontologyId, values);
        message.success(t('glossary.created', { term: values.term }));
      }
      setModalOpen(false);
      setEditing(null);
      form.resetFields();
      await load();
    } catch (error) {
      message.error(requestErrorMessage(error, t('glossary.saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (row: GlossaryTerm) => {
    try {
      await ontologyApi.deleteGlossaryTerm(ontologyId, row.id);
      message.success(t('glossary.deleted', { term: row.term }));
      await load();
    } catch (error) {
      message.error(requestErrorMessage(error, t('glossary.deleteFailed')));
    }
  };

  const check = async (value: string) => {
    const text = value.trim();
    if (!text) return;
    try {
      setPreview(await ontologyApi.previewGlossary(ontologyId, text));
    } catch (error) {
      message.error(requestErrorMessage(error, t('glossary.previewFailed')));
    }
  };

  const columns = [
    {
      title: t('glossary.object'),
      key: 'object',
      render: (_: unknown, row: GlossaryTerm) => (
        <Space orientation="vertical" size={0}>
          <Text strong>{row.objectName}</Text>
          <Text type="secondary" code>{row.objectCode}</Text>
        </Space>
      ),
    },
    { title: t('glossary.term'), dataIndex: 'term', key: 'term', render: (value: string) => <Text strong>{value}</Text> },
    {
      title: t('glossary.kind'),
      dataIndex: 'kind',
      key: 'kind',
      render: (value: string) => <Tag>{label(GLOSSARY_KIND, value)}</Tag>,
    },
    {
      title: t('glossary.status'),
      dataIndex: 'status',
      key: 'status',
      render: (value: string) => (
        <Tag color={value === 'active' ? 'green' : 'default'}>{label(GLOSSARY_STATUS, value)}</Tag>
      ),
    },
    { title: t('glossary.weight'), dataIndex: 'weight', key: 'weight' },
    {
      title: t('glossary.note'),
      dataIndex: 'note',
      key: 'note',
      render: (value: string) => value || '-',
    },
    { title: t('glossary.updatedAt'), dataIndex: 'updatedAt', key: 'updatedAt' },
    ...(canWrite ? [{
      title: t('glossary.actions'),
      key: 'actions',
      render: (_: unknown, row: GlossaryTerm) => (
        <Space>
          <Button type="link" onClick={() => openEdit(row)}>{t('glossary.edit')}</Button>
          <Popconfirm
            title={t('glossary.deleteConfirm', { term: row.term })}
            okText={t('glossary.delete')}
            okButtonProps={{ danger: true }}
            onConfirm={() => void remove(row)}
          >
            <Button type="link" danger>{t('glossary.delete')}</Button>
          </Popconfirm>
        </Space>
      ),
    }] : []),
  ];

  return (
    <Card
      title={t('glossary.title')}
      extra={canWrite ? (
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
          {t('glossary.newTerm')}
        </Button>
      ) : null}
    >
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        title={t('glossary.hintTitle')}
        description={t('glossary.hint')}
      />

      <Space wrap style={{ marginBottom: 16 }}>
        <Select
          allowClear
          showSearch
          optionFilterProp="label"
          style={{ width: 240 }}
          placeholder={t('glossary.filterObject')}
          value={objectCode || undefined}
          disabled={!!lockedObjectCode}
          onChange={(value) => setObjectCode(value ?? '')}
          options={(data?.objects ?? []).map((item) => ({
            value: item.code,
            label: `${item.name} · ${item.code}`,
          }))}
        />
        <Select
          allowClear
          style={{ width: 150 }}
          placeholder={t('glossary.filterStatus')}
          value={status || undefined}
          onChange={(value) => setStatus(value ?? '')}
          options={(data?.statuses ?? []).map((value) => ({
            value,
            label: label(GLOSSARY_STATUS, value),
          }))}
        />
        <Input.Search
          style={{ width: 380 }}
          placeholder={t('glossary.previewPlaceholder')}
          enterButton={t('glossary.previewAction')}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onSearch={(value) => void check(value)}
        />
      </Space>

      {preview && (
        preview.matched ? (
          <Alert
            type="success"
            showIcon
            style={{ marginBottom: 16 }}
            title={t('glossary.previewHit', {
              object: `${preview.objectName} · ${preview.objectCode}`,
              term: preview.matchedTerm,
              by: t(`glossary.matchedBy.${preview.matchedBy}`),
            })}
          />
        ) : (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 16 }}
            title={t('glossary.previewMiss')}
            description={t('glossary.previewMissHint')}
          />
        )
      )}

      {!loading && (data?.items.length ?? 0) === 0 ? (
        <Empty description={t('glossary.empty')}>
          {canWrite && (
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
              {t('glossary.newTerm')}
            </Button>
          )}
        </Empty>
      ) : (
        <Table
          rowKey="id"
          size="small"
          loading={loading}
          dataSource={data?.items ?? []}
          columns={columns}
          pagination={false}
        />
      )}

      <Modal
        open={modalOpen}
        title={editing ? t('glossary.editTitle') : t('glossary.createTitle')}
        onCancel={() => { setModalOpen(false); setEditing(null); form.resetFields(); }}
        onOk={() => form.submit()}
        okText={editing ? t('glossary.save') : t('glossary.create')}
        cancelText={t('glossary.cancel')}
        confirmLoading={saving}
        width={520}
        forceRender
      >
        <Form form={form} name="glossary-term" layout="vertical" onFinish={save}>
          <Form.Item name="objectCode" label={t('glossary.object')} rules={[{ required: true }]}>
            <Select
              disabled={editing != null}
              showSearch
              optionFilterProp="label"
              options={(data?.objects ?? []).map((item) => ({
                value: item.code,
                label: `${item.name} · ${item.code}`,
              }))}
            />
          </Form.Item>
          <Form.Item
            name="term"
            label={t('glossary.term')}
            rules={[{ required: true, message: t('glossary.termRequired') }]}
          >
            <Input maxLength={64} placeholder={t('glossary.termPlaceholder')} />
          </Form.Item>
          <Form.Item name="kind" label={t('glossary.kind')} rules={[{ required: true }]}>
            <Select options={Object.keys(GLOSSARY_KIND).map((value) => ({
              value,
              label: label(GLOSSARY_KIND, value),
            }))} />
          </Form.Item>
          <Space size="large">
            <Form.Item name="weight" label={t('glossary.weight')} tooltip={t('glossary.weightHint')}>
              <InputNumber min={0} max={1000} />
            </Form.Item>
            <Form.Item name="status" label={t('glossary.status')}>
              <Select
                style={{ width: 160 }}
                options={Object.keys(GLOSSARY_STATUS).map((value) => ({
                  value,
                  label: label(GLOSSARY_STATUS, value),
                }))}
              />
            </Form.Item>
          </Space>
          <Form.Item name="note" label={t('glossary.note')}>
            <Input.TextArea rows={2} placeholder={t('glossary.notePlaceholder')} />
          </Form.Item>
        </Form>
      </Modal>
    </Card>
  );
};

export default GlossaryPanel;
