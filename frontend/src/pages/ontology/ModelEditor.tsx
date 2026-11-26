import React, { useContext, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Popconfirm, Select, Space, Switch, message } from 'antd';
import { ontologyApi, requestErrorMessage } from '../../api';
import { AuthContext } from '../../auth/context';
import { CAPABILITIES } from '../../auth/session';
import { useLabel, useT } from '../../i18n/locale';
import { CARDINALITY, RELATION_KIND } from '../../i18n/labels';
import type {
  BusinessAttribute, BusinessObject, BusinessRelation, ModelCatalog, ModelDeclarationInput, ModelElementKind, OntologyDetail,
} from '../../types';

type Element = BusinessObject | BusinessAttribute | BusinessRelation;

/** Author declarations through the same governed API a generated project can call. */
const ModelEditor: React.FC<{
  kind: ModelElementKind;
  detail: OntologyDetail;
  element?: Element;
  /** Preselected values when creating from a graph node or a relation edge. */
  defaults?: Partial<ModelDeclarationInput>;
  /** Distinguishes "add attribute" from "add relation" when both sit in one panel. */
  triggerLabel?: string;
  onChanged: () => Promise<void>;
}> = ({ kind, detail, element, defaults, triggerLabel, onChanged }) => {
  const auth = useContext(AuthContext);
  const t = useT();
  const label = useLabel();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [error, setError] = useState('');
  const [form] = Form.useForm<ModelDeclarationInput>();
  const objectId = Form.useWatch('objectId', form) ?? (element as BusinessAttribute | undefined)?.objectId;
  const dataType = Form.useWatch('dataType', form) ?? (element as BusinessAttribute | undefined)?.dataType;
  const owner = detail.objects.find((item) => item.id === objectId);
  const columns = catalog?.tables.find((item) => item.id === owner?.sourceTableId)?.columns ?? [];
  const compatibleValueTypes = (detail.valueTypes ?? []).filter((valueType) => {
    if (valueType.status !== 'active') return false;
    const storage = (dataType ?? '').toLowerCase();
    const base = valueType.baseType;
    return (
      (['string', 'text'].includes(storage) && ['string', 'text'].includes(base))
      || (storage === 'integer' && base === 'integer')
      || (storage === 'number' && ['integer', 'number'].includes(base))
      || (storage === 'boolean' && base === 'boolean')
      || (storage === 'date' && base === 'date')
      || (storage === 'datetime' && base === 'datetime')
    );
  });
  const ontologyId = detail.ontology.id;

  if (detail.ontology.status !== 'draft' || !auth?.can(CAPABILITIES.write)) return null;
  // Derived attributes have a dedicated expression/unit authoring path.
  if (kind === 'attributes' && (element as BusinessAttribute | undefined)?.derived) return null;

  const begin = async () => {
    setBusy(true);
    setError('');
    try {
      const loaded = await ontologyApi.modelCatalog(ontologyId);
      setCatalog(loaded);
      setOpen(true);
    } catch (cause) {
      message.error(requestErrorMessage(cause, t('ontology.modelLoadFailed')));
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    let values: ModelDeclarationInput;
    try {
      values = await form.validateFields();
    } catch {
      return;
    }
    setBusy(true);
    setError('');
    try {
      await ontologyApi.saveModelElement(ontologyId, kind, values, element?.id);
      setOpen(false);
      message.success(t('ontology.modelSaved'));
      await onChanged();
    } catch (cause) {
      setError(requestErrorMessage(cause, t('ontology.modelSaveFailed')));
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!element) return;
    setBusy(true);
    try {
      await ontologyApi.deleteModelElement(ontologyId, kind, element.id);
      message.success(t('ontology.modelDeleted'));
      await onChanged();
    } catch (cause) {
      message.error(requestErrorMessage(cause, t('ontology.modelDeleteFailed')));
    } finally {
      setBusy(false);
    }
  };

  const options = detail.objects.map((item) => ({ value: item.id, label: `${item.name} (${item.code})` }));
  // Pick only fields that belong to this declaration. Sending the summary wholesale
  // would include read-only fields, which the API deliberately rejects.
  const initial: ModelDeclarationInput = {
    code: element?.code ?? '',
    name: element?.name ?? '',
    ...(kind === 'objects' ? {
      sourceTableId: (element as BusinessObject | undefined)?.sourceTableId,
      description: (element as BusinessObject | undefined)?.description ?? '',
    } : kind === 'attributes' ? {
      objectId: (element as BusinessAttribute | undefined)?.objectId,
      sourceColumnId: (element as BusinessAttribute | undefined)?.sourceColumnId,
      dataType: (element as BusinessAttribute | undefined)?.dataType ?? 'text',
      required: (element as BusinessAttribute | undefined)?.required ?? false,
      valueTypeCode: (element as BusinessAttribute | undefined)?.valueTypeCode ?? '',
    } : {
      sourceObjectId: (element as BusinessRelation | undefined)?.sourceObjectId,
      targetObjectId: (element as BusinessRelation | undefined)?.targetObjectId,
      cardinality: (element as BusinessRelation | undefined)?.cardinality ?? 'many_to_one',
      relationKind: (element as BusinessRelation | undefined)?.relationKind ?? 'association',
      optional: (element as BusinessRelation | undefined)?.optional ?? true,
    }),
    ...defaults,
  };
  const required = [{ required: true, message: t('ontology.modelRequired') }];
  return (
    <Space style={{ marginBottom: element ? 0 : 12 }}>
      <Button type={element ? 'link' : 'primary'} loading={busy} onClick={() => void begin()}>
        {element ? t('ontology.modelEdit') : (triggerLabel ?? t('ontology.modelAdd'))}
      </Button>
      {element && (
        <Popconfirm title={t('ontology.modelDeleteConfirm')} onConfirm={remove}>
          <Button type="link" danger disabled={busy}>{t('ontology.modelDelete')}</Button>
        </Popconfirm>
      )}
      {open && (
        <Modal
          open title={t(element ? 'ontology.modelEdit' : 'ontology.modelAdd')}
          onCancel={() => setOpen(false)} onOk={() => void save()} confirmLoading={busy}
          okText={t('ontology.modelSave')} cancelText={t('ontology.modelCancel')}
        >
          <Alert type="info" showIcon title={t('ontology.modelGovernanceHint')} style={{ marginBottom: 16 }} />
          {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 16 }} />}
          <Form form={form} layout="vertical" initialValues={initial} preserve={false}>
            <Form.Item
              name="code" label={t('ontology.code')}
              rules={[...required, { pattern: /^[A-Za-z_][A-Za-z0-9_]{0,63}$/, message: t('ontology.identifierRule') }]}
            >
              <Input disabled={!!element} maxLength={64} />
            </Form.Item>
            <Form.Item name="name" label={t('ontology.name')} rules={required}><Input maxLength={255} /></Form.Item>
            {kind === 'objects' && (
              <>
                <Form.Item name="sourceTableId" label={t('ontology.sourceTable')} rules={required}>
                  <Select showSearch optionFilterProp="label" options={catalog?.tables.map((item) => ({
                    value: item.id, label: `${item.source} / ${item.name}`,
                  }))} />
                </Form.Item>
                <Form.Item name="description" label={t('ontology.description')}><Input.TextArea maxLength={4000} /></Form.Item>
              </>
            )}
            {kind === 'attributes' && (
              <>
                <Form.Item name="objectId" label={t('ontology.targetObject')} rules={required}>
                  <Select options={options} disabled={!!element} onChange={() => form.setFieldValue('sourceColumnId', undefined)} />
                </Form.Item>
                <Form.Item name="sourceColumnId" label={t('ontology.sourceColumn')} rules={required}>
                  <Select options={columns.map((item) => ({ value: item.id, label: `${item.name} (${item.dataType})` }))} />
                </Form.Item>
                <Form.Item name="dataType" label={t('ontology.dataType')} rules={required}>
                  <Select
                    options={catalog?.dataTypes.map((value) => ({ value, label: value }))}
                    onChange={() => form.setFieldValue('valueTypeCode', '')}
                  />
                </Form.Item>
                <Form.Item name="valueTypeCode" label={t('valueTypes.fieldLabel')} tooltip={t('valueTypes.fieldHint')}>
                  <Select
                    allowClear
                    placeholder={t('valueTypes.fieldNone')}
                    options={compatibleValueTypes.map((valueType) => ({
                      value: valueType.code,
                      label: `${valueType.name} (${valueType.code})`,
                    }))}
                  />
                </Form.Item>
                <Form.Item name="required" label={t('ontology.modelRequiredField')} valuePropName="checked"><Switch /></Form.Item>
              </>
            )}
            {kind === 'relations' && (
              <>
                <Form.Item name="sourceObjectId" label={t('ontology.modelSourceObject')} rules={required}>
                  <Select options={options} />
                </Form.Item>
                <Form.Item name="targetObjectId" label={t('ontology.targetObject')} rules={required}>
                  <Select options={options} />
                </Form.Item>
                <Form.Item name="cardinality" label={t('ontology.modelCardinality')} rules={required}>
                  <Select options={catalog?.cardinalities.map((value) => ({ value, label: label(CARDINALITY, value) }))} />
                </Form.Item>
                <Form.Item name="relationKind" label={t('ontology.type')} rules={required}>
                  <Select options={catalog?.relationKinds.map((value) => ({ value, label: label(RELATION_KIND, value) }))} />
                </Form.Item>
                <Form.Item name="optional" label={t('ontology.modelOptional')} valuePropName="checked"><Switch /></Form.Item>
              </>
            )}
          </Form>
        </Modal>
      )}
    </Space>
  );
};

export default ModelEditor;
