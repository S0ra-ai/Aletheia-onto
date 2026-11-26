import { useRef, useState } from 'react';
import { Button, message } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import { ontologyApi, requestErrorMessage } from '../../api';
import { useT } from '../../i18n/locale';
import type { Ontology } from '../../types';

export default function BundleDownload({ ontology }: { ontology: Ontology }) {
  const t = useT();
  const [downloading, setDownloading] = useState(false);
  const pending = useRef(false);
  if (ontology.status !== 'published') return null;

  const download = async () => {
    if (pending.current) return;
    pending.current = true;
    setDownloading(true);
    try {
      await ontologyApi.downloadBundle(ontology.id, ontology.version);
    } catch (cause) {
      message.error(requestErrorMessage(cause, t('bundle.exportFailed')));
    } finally {
      pending.current = false;
      setDownloading(false);
    }
  };

  return <Button icon={<DownloadOutlined />} loading={downloading} onClick={() => void download()}>
    {t('bundle.exportAction')}
  </Button>;
}
