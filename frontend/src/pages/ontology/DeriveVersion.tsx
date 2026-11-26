import { useContext, useRef, useState } from 'react';
import { Alert, Button, Form, Input, Modal, message } from 'antd';
import { useNavigate } from 'react-router-dom';
import { ontologyApi, requestErrorMessage } from '../../api';
import { AuthContext } from '../../auth/context';
import { CAPABILITIES } from '../../auth/session';
import { useT } from '../../i18n/locale';
import type { Ontology } from '../../types';

export default function DeriveVersion({ ontology }: { ontology: Ontology }) {
  const auth = useContext(AuthContext);
  const t = useT();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState('');
  const [error, setError] = useState('');
  const pending = useRef(false);

  if (ontology.status !== 'published' || !auth?.can(CAPABILITIES.publish)) return null;

  const derive = async () => {
    if (pending.current) return;
    const value = version.trim();
    if (!value || value.length > 50 || /\p{Cc}/u.test(version)) {
      setError(t('ontology.deriveVersionInvalid'));
      return;
    }
    if (value === ontology.version) {
      setError(t('ontology.deriveVersionDifferent'));
      return;
    }
    pending.current = true;
    setBusy(true);
    setError('');
    try {
      const result = await ontologyApi.derive(ontology.id, value);
      message.success(t('ontology.deriveSucceeded', {
        version: result.version, mappings: result.mappingCount,
      }));
      setOpen(false);
      navigate(`/ontology/${result.id}?tab=compare&base=${ontology.id}`);
    } catch (cause) {
      setError(requestErrorMessage(cause, t('ontology.deriveFailed')));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };

  return <>
    <Button onClick={() => { setVersion(''); setError(''); setOpen(true); }}>
      {t('ontology.deriveAction')}
    </Button>
    {open && <Modal
      open
      title={t('ontology.deriveAction')}
      okText={t('ontology.deriveConfirm')}
      cancelText={t('shell.common.cancel')}
      confirmLoading={busy}
      cancelButtonProps={{ disabled: busy }}
      closable={!busy}
      keyboard={!busy}
      mask={{ closable: !busy }}
      onCancel={() => { if (!pending.current) setOpen(false); }}
      onOk={() => void derive()}
    >
      <Alert type="info" showIcon title={t('ontology.deriveFrom', {
        name: ontology.name, version: ontology.version,
      })} description={t('ontology.deriveHint')} style={{ marginBottom: 16 }} />
      {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 16 }} />}
      <Form layout="vertical">
        <Form.Item label={t('ontology.deriveVersion')} required>
          <Input
            aria-label={t('ontology.deriveVersion')}
            value={version}
            maxLength={50}
            disabled={busy}
            onChange={event => setVersion(event.target.value)}
            onPressEnter={() => void derive()}
            placeholder={t('ontology.deriveVersionPlaceholder')}
          />
        </Form.Item>
      </Form>
    </Modal>}
  </>;
}
