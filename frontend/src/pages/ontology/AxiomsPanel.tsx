import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Empty,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import { PlusOutlined } from '@ant-design/icons';

import { ontologyApi, requestErrorMessage } from '../../api';
import { CONSTRAINT_KIND } from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import type { AxiomInput, AxiomKindInfo, AxiomList, OntologyAxiom } from '../../types';

const { Text, Paragraph } = Typography;

const AxiomsPanel: React.FC<{
  ontologyId: number;
  editable: boolean;
}> = ({ ontologyId, editable }) => {
  const t = useT();
  const label = useLabel();
  const [data, setData] = useState<AxiomList | null>(null);
  const [kinds, setKinds] = useState<AxiomKindInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [form] = Form.useForm<AxiomInput>();
  const selectedKind = Form.useWatch('kind', form);
  const kindInfo = useMemo(
    () => kinds.find((item) => item.kind === selectedKind),
    [kinds, selectedKind],
  );
  const needsObject = selectedKind === 'disjoint_types' || selectedKind === 'disjoint_attributes';

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [axioms, descriptions] = await Promise.all([
        ontologyApi.listAxioms(ontologyId),
        ontologyApi.axiomKinds(),
      ]);
      setData(axioms);
      setKinds(descriptions.items);
    } catch (cause) {
      setError(requestErrorMessage(cause, t('constraints.axiomLoadFailed')));
    } finally {
      setLoading(false);
    }
  }, [ontologyId, t]);

  useEffect(() => { void load(); }, [load]);

  const begin = () => {
    form.resetFields();
    form.setFieldsValue({ kind: 'irreflexive_relation', object: '', note: '' });
    setOpen(true);
  };

  const save = async () => {
    let values: AxiomInput;
    try {
      values = await form.validateFields();
    } catch {
      return;
    }
    setSaving(true);
    setOpen(true);
    try {
      await ontologyApi.declareAxiom(ontologyId, values);
      message.success(t('constraints.axiomCreated', { code: values.code }));
      setOpen(false);
      await load();
    } catch (cause) {
      setError(requestErrorMessage(cause, t('constraints.axiomSaveFailed')));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (axiom: OntologyAxiom) => {
    try {
      await ontologyApi.deleteAxiom(ontologyId, axiom.code);
      message.success(t('constraints.axiomDeleted', { code: axiom.code }));
      await load();
    } catch (cause) {
      message.error(requestErrorMessage(cause, t('constraints.axiomDeleteFailed')));
    }
  };

  return (
    <Card
      title={t('constraints.axioms')}
      extra={editable ? <Button type="primary" icon={<PlusOutlined />} onClick={begin}>{t('constraints.axiomCreate')}</Button> : null}
    >
      <Paragraph type="secondary">{t('constraints.axiomsHint')}</Paragraph>
      {!editable && <Alert type="info" showIcon title={t('constraints.axiomReadOnly')} style={{ marginBottom: 12 }} />}
      {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 12 }} />}
      {data && data.satisfied && data.items.length > 0 && (
        <Alert type="success" showIcon title={t('constraints.axiomSatisfied')} style={{ marginBottom: 12 }} />
      )}
      {data && !data.satisfied && (
        <Alert
          type="error"
          showIcon
          title={t('constraints.axiomViolated')}
          description={data.violations.map((violation) => `${violation.code}: ${violation.detail}`).join(' · ')}
          style={{ marginBottom: 12 }}
        />
      )}
      <Table<OntologyAxiom>
        rowKey="code"
        size="small"
        loading={loading}
        dataSource={data?.items ?? []}
        pagination={false}
        locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('constraints.axiomEmpty')} /> }}
        columns={[
          { title: t('constraints.axiomCode'), dataIndex: 'code', key: 'code', render: (value: string) => <Text code>{value}</Text> },
          {
            title: t('constraints.axiomKind'),
            dataIndex: 'kind',
            key: 'kind',
            render: (value: string) => <Tag color="purple">{label(CONSTRAINT_KIND, value)}</Tag>,
          },
          { title: t('constraints.axiomSubject'), dataIndex: 'subject', key: 'subject', render: (value: string) => <Text code>{value}</Text> },
          { title: t('constraints.axiomObject'), dataIndex: 'object', key: 'object', render: (value: string) => value ? <Text code>{value}</Text> : '—' },
          { title: t('constraints.axiomNote'), dataIndex: 'note', key: 'note', render: (value: string) => value || '—' },
          ...(editable ? [{
            title: t('operations.actions'),
            key: 'actions',
            render: (_: unknown, row: OntologyAxiom) => (
              <Popconfirm
                title={t('constraints.axiomDeleteConfirm', { code: row.code })}
                okText={t('operations.delete')}
                cancelText={t('operations.cancel')}
                onConfirm={() => void remove(row)}
              >
                <Button type="link" danger>{t('operations.delete')}</Button>
              </Popconfirm>
            ),
          }] : []),
        ]}
      />

      <Modal
        open={open}
        title={t('constraints.axiomCreate')}
        onCancel={() => { if (!saving) setOpen(false); }}
        onOk={() => void save()}
        okText={t('operations.save')}
        cancelText={t('operations.cancel')}
        confirmLoading={saving}
        width={680}
        forceRender
      >
        <Alert type="info" showIcon title={t('constraints.axiomCreateHint')} style={{ marginBottom: 16 }} />
        {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 16 }} />}
        <Form form={form} layout="vertical">
          <Form.Item
            name="code"
            label={t('constraints.axiomCode')}
            rules={[
              { required: true, message: t('constraints.axiomCodeRequired') },
              { pattern: /^[A-Za-z_][A-Za-z0-9_]{0,63}$/, message: t('ontology.identifierRule') },
            ]}
          >
            <Input maxLength={64} placeholder="parties_are_distinct" />
          </Form.Item>
          <Form.Item
            name="kind"
            label={t('constraints.axiomKind')}
            rules={[{ required: true, message: t('constraints.axiomKindRequired') }]}
          >
            <Select
              options={kinds.map((item) => ({
                value: item.kind,
                label: `${label(CONSTRAINT_KIND, item.kind)} · ${item.summary}`,
              }))}
            />
          </Form.Item>
          {kindInfo && (
            <Alert
              type="warning"
              showIcon
              title={`${t('constraints.axiomConsequence')}：${kindInfo.consequence}`}
              style={{ marginBottom: 16 }}
            />
          )}
          <Form.Item
            name="subject"
            label={t('constraints.axiomSubject')}
            extra={t('constraints.axiomOperandHint')}
            rules={[{ required: true, message: t('constraints.axiomSubjectRequired') }]}
          >
            <Input maxLength={500} placeholder="contract" />
          </Form.Item>
          <Form.Item
            name="object"
            label={t('constraints.axiomObject')}
            rules={[{ required: needsObject, message: t('constraints.axiomObjectRequired') }]}
          >
            <Input maxLength={500} placeholder="corporate_customer" disabled={!needsObject} />
          </Form.Item>
          <Form.Item name="note" label={t('constraints.axiomNote')}>
            <Input.TextArea rows={2} maxLength={4000} />
          </Form.Item>
        </Form>
      </Modal>
    </Card>
  );
};

export default AxiomsPanel;
