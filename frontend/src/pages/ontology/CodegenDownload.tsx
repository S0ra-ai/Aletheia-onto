import { useContext, useRef, useState } from 'react';
import { Alert, Button, Modal, Typography } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import { ontologyApi, requestErrorMessage } from '../../api';
import { AuthContext } from '../../auth/context';
import { CAPABILITIES } from '../../auth/session';
import { useT } from '../../i18n/locale';
import type { Ontology } from '../../types';

export default function CodegenDownload({ ontology }: { ontology: Ontology }) {
  const auth = useContext(AuthContext);
  const t = useT();
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const pending = useRef(false);
  if (ontology.status !== 'published' || !auth?.can(CAPABILITIES.read)) return null;

  const download = async () => {
    if (pending.current) return;
    pending.current = true;
    setSaving(true);
    setError('');
    try {
      await ontologyApi.downloadTypescript(ontology.id);
      setOpen(false);
    } catch (cause) {
      setError(requestErrorMessage(cause, t('ontology.codegenFailed')));
    } finally {
      pending.current = false;
      setSaving(false);
    }
  };

  return <>
    <Button icon={<DownloadOutlined />} onClick={() => { setError(''); setOpen(true); }}>
      {t('ontology.codegenTitle')}
    </Button>
    {open && <Modal
      open title={t('ontology.codegenTitle')}
      okText={t('ontology.codegenDownload')} cancelText={t('shell.common.cancel')}
      confirmLoading={saving} cancelButtonProps={{ disabled: saving }}
      closable={!saving} keyboard={!saving} mask={{ closable: !saving }}
      onCancel={() => { if (!pending.current) setOpen(false); }}
      onOk={() => void download()}
    >
      <Typography.Paragraph strong>
        {t('ontology.codegenVersion', { name: ontology.name, version: ontology.version })}
      </Typography.Paragraph>
      <Typography.Paragraph>{t('ontology.codegenContent')}</Typography.Paragraph>
      <Typography.Paragraph>{t('ontology.codegenUsage')}</Typography.Paragraph>
      <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
        {'import { OntologyClient, FetchTransport } from "./ontology";\n\n'
          + 'const client = new OntologyClient(\n  new FetchTransport("", () => accessToken),\n);'}
      </pre>
      <Alert type="info" showIcon title={t('ontology.codegenNote')} />
      {error && <Alert type="error" title={error} style={{ marginTop: 16 }} />}
    </Modal>}
  </>;
}
