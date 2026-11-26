import { useRef, useState } from 'react';
import {
  Alert, Button, Descriptions, Form, Input, Modal, Select, Space, Typography, Upload, message,
} from 'antd';
import { ImportOutlined } from '@ant-design/icons';
import { ontologyApi, requestErrorMessage } from '../../api';
import { useT } from '../../i18n/locale';
import type { DataSource, OntologyBundleImportResult } from '../../types';
import {
  bundleCount, parseOntologyBundle, suggestedBinding, type ParsedOntologyBundle,
} from './ontologyBundle';

const { Dragger } = Upload;
const MAX_BYTES = 5 * 1024 * 1024;

export default function OntologyBundleImport({
  dataSources,
  onImported,
}: {
  dataSources: DataSource[];
  onImported: (result: OntologyBundleImportResult) => void;
}) {
  const t = useT();
  const [form] = Form.useForm();
  const [open, setOpen] = useState(false);
  const [parsed, setParsed] = useState<ParsedOntologyBundle | null>(null);
  const [bindings, setBindings] = useState<Record<string, number>>({});
  const [fileName, setFileName] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const pending = useRef(false);

  const reset = () => {
    setParsed(null);
    setBindings({});
    setFileName('');
    setError('');
    form.resetFields();
  };

  const readFile = async (file: File): Promise<void> => {
    setError('');
    if (file.size > MAX_BYTES) {
      setError(t('bundle.fileTooLarge'));
      return;
    }
    try {
      const value = parseOntologyBundle(await file.text());
      setParsed(value);
      setFileName(file.name);
      setBindings(Object.fromEntries(
        value.sources.flatMap(source => {
          const selected = suggestedBinding(source, dataSources);
          return selected == null ? [] : [[source.key, selected]];
        }),
      ));
      form.setFieldsValue({
        version: value.version,
        name: value.name,
        domain: value.domain,
      });
    } catch {
      setParsed(null);
      setBindings({});
      setFileName('');
      setError(t('bundle.invalidFile'));
    }
  };

  const submit = async () => {
    if (pending.current || parsed == null) return;
    try {
      const values = await form.validateFields() as { version: string; name: string; domain: string };
      if (parsed.sources.some(source => bindings[source.key] == null)) {
        setError(t('bundle.bindingsRequired'));
        return;
      }
      pending.current = true;
      setSaving(true);
      setError('');
      const result = await ontologyApi.importBundle({
        bundle: parsed.bundle,
        version: values.version,
        name: values.name,
        domain: values.domain,
        sourceBindings: bindings,
      });
      message.success(t('bundle.imported', {
        name: result.name, version: result.version, objects: result.counts.objects,
      }));
      setOpen(false);
      reset();
      onImported(result);
    } catch (cause) {
      if (cause && typeof cause === 'object' && 'errorFields' in cause) return;
      setError(requestErrorMessage(cause, t('bundle.importFailed')));
    } finally {
      pending.current = false;
      setSaving(false);
    }
  };

  return <>
    <Button icon={<ImportOutlined />} onClick={() => setOpen(true)}>
      {t('bundle.importAction')}
    </Button>
    {open && <Modal
      open title={t('bundle.importTitle')}
      okText={t('bundle.importSubmit')} cancelText={t('shell.common.cancel')}
      confirmLoading={saving} cancelButtonProps={{ disabled: saving }}
      closable={!saving} keyboard={!saving} mask={{ closable: !saving }}
      width={760}
      onCancel={() => { if (!pending.current) { setOpen(false); reset(); } }}
      onOk={() => void submit()}
    >
      <Alert type="info" showIcon title={t('bundle.importHint')} style={{ marginBottom: 16 }} />
      <Dragger
        accept=".json,application/json" maxCount={1} showUploadList={false}
        disabled={saving}
        beforeUpload={file => { void readFile(file); return false; }}
      >
        <p className="ant-upload-drag-icon"><ImportOutlined /></p>
        <p className="ant-upload-text">{fileName || t('bundle.chooseFile')}</p>
        <p className="ant-upload-hint">{t('bundle.fileHint')}</p>
      </Dragger>
      {error && <Alert type="error" title={error} style={{ marginTop: 16 }} />}
      {parsed && <>
        <Form form={form} layout="vertical" style={{ marginTop: 16 }} disabled={saving}>
          <Space wrap align="start">
            <Form.Item name="version" label={t('bundle.version')} rules={[{ required: true, message: t('bundle.versionRequired') }]}>
              <Input maxLength={50} style={{ width: 180 }} />
            </Form.Item>
            <Form.Item name="name" label={t('bundle.name')} rules={[{ required: true, message: t('bundle.nameRequired') }]}>
              <Input maxLength={255} style={{ width: 280 }} />
            </Form.Item>
            <Form.Item name="domain" label={t('bundle.domain')} rules={[{ required: true, message: t('bundle.domainRequired') }]}>
              <Input maxLength={255} style={{ width: 220 }} />
            </Form.Item>
          </Space>
        </Form>
        <Descriptions column={6} size="small" style={{ marginBottom: 12 }}>
          <Descriptions.Item label={t('bundle.objects')}>{bundleCount(parsed.bundle, 'objects')}</Descriptions.Item>
          <Descriptions.Item label={t('bundle.attributes')}>{bundleCount(parsed.bundle, 'attributes')}</Descriptions.Item>
          <Descriptions.Item label={t('bundle.relations')}>{bundleCount(parsed.bundle, 'relations')}</Descriptions.Item>
          <Descriptions.Item label={t('bundle.rules')}>{bundleCount(parsed.bundle, 'rules')}</Descriptions.Item>
          <Descriptions.Item label={t('bundle.mappings')}>{bundleCount(parsed.bundle, 'mappings')}</Descriptions.Item>
          <Descriptions.Item label={t('bundle.fileName')}>{fileName}</Descriptions.Item>
        </Descriptions>
        {parsed.sources.length === 0
          ? <Alert type="warning" showIcon title={t('bundle.noSources')} />
          : <Space orientation="vertical" style={{ width: '100%' }} size={10}>
            <Typography.Text strong>{t('bundle.bindTitle')}</Typography.Text>
            {parsed.sources.map(source => <div key={source.key}>
              <Space wrap>
                <Typography.Text>{source.name}</Typography.Text>
                <Typography.Text type="secondary">{source.sourceType || t('bundle.unknownType')}</Typography.Text>
                <Typography.Text type="secondary">
                  {t('bundle.tables', { count: source.tables.length })}
                </Typography.Text>
                <Select
                  aria-label={t('bundle.bindSource', { name: source.name })}
                  style={{ minWidth: 300 }}
                  placeholder={t('bundle.selectSource')}
                  value={bindings[source.key]}
                  onChange={value => setBindings(previous => ({ ...previous, [source.key]: value }))}
                  options={dataSources.map(item => ({
                    value: item.id,
                    label: `${item.name} (${item.sourceType})`,
                  }))}
                />
              </Space>
              <Typography.Text type="secondary" style={{ display: 'block', fontSize: 12 }}>
                {source.tables.join(', ')}
              </Typography.Text>
            </div>)}
          </Space>}
      </>}
    </Modal>}
  </>;
}
