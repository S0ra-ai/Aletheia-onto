import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Descriptions,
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
import {
  ClearOutlined,
  LineChartOutlined,
  ReloadOutlined,
  SaveOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { useSearchParams } from 'react-router-dom';

import { ontologyApi, requestErrorMessage } from '../../api';
import { useT } from '../../i18n/locale';
import type { MessageKey } from '../../i18n/messages';
import type {
  AnalyticsBookmark,
  AnalyticsChartSpec,
  AnalyticsChartType,
  AnalyticsQueryResult,
  Metric,
  Ontology,
} from '../../types';

const { Title, Text, Paragraph } = Typography;

const CHART_TYPES: AnalyticsChartType[] = ['kpi', 'bar', 'line', 'table'];

type Translate = (key: MessageKey, params?: Record<string, string | number>) => string;

const CHART_LABEL_KEYS: Record<AnalyticsChartType, MessageKey> = {
  kpi: 'analytics.chart.kpi',
  bar: 'analytics.chart.bar',
  line: 'analytics.chart.line',
  table: 'analytics.chart.table',
};
const SOURCE_LABEL_KEYS: Record<'metric' | 'inferred', MessageKey> = {
  metric: 'analytics.source.metric',
  inferred: 'analytics.source.inferred',
};
const CONFIDENCE_LABEL_KEYS: Record<'high' | 'medium' | 'low', MessageKey> = {
  high: 'analytics.confidence.high',
  medium: 'analytics.confidence.medium',
  low: 'analytics.confidence.low',
};

const chartLabel = (type: AnalyticsChartType, t: Translate): string => t(CHART_LABEL_KEYS[type]);

/** A deliberately small chart: the server supplies the spec and a compact result set. */
const ChartView: React.FC<{ spec: AnalyticsChartSpec; t: Translate }> = ({ spec, t }) => {
  const rows = spec.rows ?? [];
  if (spec.type === 'kpi') {
    const value = rows[0]?.value;
    return (
      <Card size="small" title={spec.title || t('analytics.chartTitleFallback')} style={{ minHeight: 160 }}>
        <div style={{ fontSize: 34, fontWeight: 600, lineHeight: 1.2 }}>
          {value == null ? '—' : String(value)}
          {spec.unit && <span style={{ fontSize: 15, marginLeft: 8, fontWeight: 400 }}>{spec.unit}</span>}
        </div>
      </Card>
    );
  }
  if (spec.type === 'bar') {
    const display = rows.slice(0, 16);
    const max = Math.max(1, ...display.map((row) => Number(row[spec.y]) || 0));
    return (
      <Card size="small" title={spec.title || t('analytics.chartTitleFallback')}>
        <Space orientation="vertical" size={8} style={{ width: '100%' }}>
          {display.map((row, index) => {
            const value = Number(row[spec.y]) || 0;
            return (
              <div key={`${String(row[spec.x])}-${index}`} style={{ display: 'grid', gridTemplateColumns: 'minmax(90px, 0.3fr) 1fr 80px', gap: 10, alignItems: 'center' }}>
                <Text ellipsis={{ tooltip: String(row[spec.x] ?? '') }}>{String(row[spec.x] ?? '—')}</Text>
                <div style={{ height: 14, background: '#f0f0f0', borderRadius: 4, overflow: 'hidden' }}>
                  <div style={{ height: '100%', width: `${Math.max(2, (value / max) * 100)}%`, background: '#1677ff', borderRadius: 4 }} />
                </div>
                <Text style={{ textAlign: 'right' }}>{value}{spec.unit ? ` ${spec.unit}` : ''}</Text>
              </div>
            );
          })}
        </Space>
      </Card>
    );
  }
  if (spec.type === 'line') {
    const display = rows.slice(0, 40);
    const max = Math.max(1, ...display.map((row) => Number(row[spec.y]) || 0));
    const points = display.map((row, index) => {
      const x = display.length <= 1 ? 0 : (index / (display.length - 1)) * 100;
      const y = 100 - ((Number(row[spec.y]) || 0) / max) * 100;
      return `${x},${y}`;
    }).join(' ');
    return (
      <Card size="small" title={spec.title || t('analytics.chartTitleFallback')}>
        <div style={{ height: 190, padding: '8px 4px' }}>
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" style={{ width: '100%', height: '100%' }}>
            <line x1="0" y1="100" x2="100" y2="100" stroke="#d9d9d9" strokeWidth="0.6" />
            <polyline fill="none" stroke="#1677ff" strokeWidth="2" points={points} />
          </svg>
        </div>
        <Text type="secondary" style={{ fontSize: 12 }}>
          {display.map((row) => String(row[spec.x] ?? '')).filter(Boolean).join(' · ')}
        </Text>
      </Card>
    );
  }
  return <Text type="secondary">{t('analytics.chart.table')}</Text>;
};

const AnalyticsPage: React.FC = () => {
  const t = useT();
  const [searchParams] = useSearchParams();
  const [ontologies, setOntologies] = useState<Ontology[]>([]);
  const [ontologyId, setOntologyId] = useState<number>(() => Number(searchParams.get('ontology')) || 0);
  const [metrics, setMetrics] = useState<Metric[]>([]);
  const [bookmarks, setBookmarks] = useState<AnalyticsBookmark[]>([]);
  const requestedQuestion = searchParams.get('q') ?? '';
  const [question, setQuestion] = useState(requestedQuestion);
  const [metricCode, setMetricCode] = useState('');
  const [limit, setLimit] = useState(200);
  const [result, setResult] = useState<AnalyticsQueryResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadingPage, setLoadingPage] = useState(true);
  const [saveOpen, setSaveOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm<{ name: string; chartType: AnalyticsChartType }>();
  const autoRan = useRef(false);

  const loadOntologies = useCallback(async () => {
    setLoadingPage(true);
    try {
      const list = await ontologyApi.list();
      setOntologies(list);
      const requested = Number(searchParams.get('ontology')) || 0;
      const chosen = list.find((item) => item.id === requested) ?? list[0];
      setOntologyId(chosen?.id ?? 0);
    } catch (error) {
      message.error(requestErrorMessage(error, t('analytics.loadFailed')));
    } finally {
      setLoadingPage(false);
    }
  }, [searchParams, t]);

  useEffect(() => {
    void loadOntologies();
  }, [loadOntologies]);

  useEffect(() => {
    if (!ontologyId) return;
    let cancelled = false;
    void (async () => {
      try {
        const [metricData, saved] = await Promise.all([
          ontologyApi.listMetrics(ontologyId),
          ontologyApi.listAnalyticsBookmarks(ontologyId),
        ]);
        if (cancelled) return;
        setMetrics(metricData.items);
        setBookmarks(saved);
        if (metricCode && !metricData.items.some((item) => item.code === metricCode)) setMetricCode('');
      } catch (error) {
        if (!cancelled) message.error(requestErrorMessage(error, t('analytics.bookmarksFailed')));
      }
    })();
    return () => { cancelled = true; };
  }, [metricCode, ontologyId, t]);

  const selectedMetric = metrics.find((item) => item.code === metricCode);
  const exampleQuestion = selectedMetric
    ? `${selectedMetric.name}是多少？`
    : '合同总数是多少？';

  const ask = async (planOnly = false, textOverride?: string) => {
    if (!ontologyId) return;
    const text = (textOverride ?? question).trim() || exampleQuestion;
    if (!text) return;
    setLoading(true);
    try {
      const payload = {
        question: text,
        metricCode: metricCode || undefined,
        limit,
      };
      setResult(planOnly ? await ontologyApi.planAnalytics(ontologyId, payload) : await ontologyApi.queryAnalytics(ontologyId, payload));
    } catch (error) {
      message.error(requestErrorMessage(error, planOnly ? t('analytics.planFailed') : t('analytics.queryFailed')));
    } finally {
      setLoading(false);
    }
  };

  // A question in the address is a shareable, reproducible screen. The screenshot tool and a
  // colleague pasting a link both need the answer without clicking "ask" themselves.
  useEffect(() => {
    setQuestion(requestedQuestion);
    autoRan.current = false;
  }, [requestedQuestion]);

  useEffect(() => {
    if (!requestedQuestion || !ontologyId || autoRan.current) return;
    autoRan.current = true;
    void ask(false, requestedQuestion);
    // `ask` is intentionally not a dependency: it is re-created every render, and the ref is
    // what makes this one-shot. Listing it would re-run the effect after every result update.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ontologyId, requestedQuestion]);

  const openSave = () => {
    if (!result?.plan) return;
    form.setFieldsValue({
      name: result.plan.metricName || question.slice(0, 80),
      chartType: (result.chart?.type ?? 'bar') as AnalyticsChartType,
    });
    setSaveOpen(true);
  };

  const save = async (values: { name: string; chartType: AnalyticsChartType }) => {
    if (!ontologyId) return;
    setSaving(true);
    try {
      await ontologyApi.saveAnalyticsBookmark(ontologyId, {
        name: values.name,
        question: result?.question || question,
        metricCode: result?.plan?.metricCode || metricCode || undefined,
        chartType: values.chartType,
        limit,
      });
      message.success(t('analytics.saved', { name: values.name }));
      setSaveOpen(false);
      setBookmarks(await ontologyApi.listAnalyticsBookmarks(ontologyId));
    } catch (error) {
      message.error(requestErrorMessage(error, t('analytics.saveFailed')));
    } finally {
      setSaving(false);
    }
  };

  const runSaved = async (bookmark: AnalyticsBookmark) => {
    if (bookmark.ontologyId !== ontologyId) setOntologyId(bookmark.ontologyId);
    setLoading(true);
    try {
      const value = await ontologyApi.runAnalyticsBookmark(bookmark.ontologyId, bookmark.id);
      setQuestion(bookmark.question);
      setMetricCode(bookmark.metricCode || '');
      setResult(value);
    } catch (error) {
      message.error(requestErrorMessage(error, t('analytics.queryFailed')));
    } finally {
      setLoading(false);
    }
  };

  const removeSaved = async (bookmark: AnalyticsBookmark) => {
    try {
      await ontologyApi.deleteAnalyticsBookmark(bookmark.ontologyId, bookmark.id);
      message.success(t('analytics.deleted', { name: bookmark.name }));
      setBookmarks(await ontologyApi.listAnalyticsBookmarks(ontologyId));
    } catch (error) {
      message.error(requestErrorMessage(error, t('analytics.deleteFailed')));
    }
  };

  const resultColumns = useMemo(() => {
    const rows = result?.rows ?? [];
    if (!rows.length) return [];
    return Object.keys(rows[0]).map((key) => ({
      title: key,
      dataIndex: key,
      key,
      render: (value: unknown) => (value == null ? '—' : String(value)),
    }));
  }, [result?.rows]);

  if (loadingPage) return null;
  if (!ontologies.length) {
    return <Empty description={t('analytics.noAnswer')} />;
  }

  return (
    <div>
      <Space style={{ width: '100%', justifyContent: 'space-between', marginBottom: 16 }} align="start">
        <div>
          <Title level={4} style={{ marginBottom: 4 }}>{t('analytics.title')}</Title>
          <Paragraph type="secondary" style={{ marginBottom: 0 }}>{t('analytics.subtitle')}</Paragraph>
        </div>
        <Tag color="blue">{ontologies.find((item) => item.id === ontologyId)?.name}</Tag>
      </Space>

      <Card style={{ marginBottom: 16 }}>
        <Space wrap style={{ width: '100%', marginBottom: 12 }}>
          <Select
            style={{ width: 240 }}
            value={ontologyId || undefined}
            onChange={(value) => { setOntologyId(value); setResult(null); }}
            options={ontologies.map((item) => ({ value: item.id, label: `${item.name} · v${item.version}` }))}
          />
          <Select
            allowClear
            style={{ width: 280 }}
            placeholder={t('analytics.metricAuto')}
            value={metricCode || undefined}
            onChange={(value) => setMetricCode(value ?? '')}
            options={metrics.map((item) => ({
              value: item.code,
              label: `${item.name} · ${item.code}`,
            }))}
          />
          <Space size={4}>
            <Text type="secondary">{t('analytics.limit')}</Text>
            <InputNumber min={1} max={1000} value={limit} onChange={(value) => setLimit(value ?? 200)} style={{ width: 90 }} />
          </Space>
        </Space>
        <Input.TextArea
          rows={3}
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder={t('analytics.questionPlaceholder')}
          onPressEnter={(event) => {
            if (!event.shiftKey) {
              event.preventDefault();
              void ask(false);
            }
          }}
        />
        <Space style={{ marginTop: 12 }} wrap>
          <Button type="primary" icon={<ThunderboltOutlined />} loading={loading} onClick={() => void ask(false)}>
            {t('analytics.ask')}
          </Button>
          <Button icon={<LineChartOutlined />} loading={loading} onClick={() => void ask(true)}>
            {t('analytics.planOnly')}
          </Button>
          <Button icon={<ClearOutlined />} onClick={() => { setResult(null); setQuestion(''); }}>
            {t('analytics.clear')}
          </Button>
        </Space>
      </Card>

      {result?.requiresClarification && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          title={t('analytics.clarification')}
          description={(
            <Space orientation="vertical" size={6}>
              <Text>{result.error}</Text>
              {result.suggestions.length > 0 && (
                <Space wrap>
                  <Text type="secondary">{t('analytics.suggestions')}</Text>
                  {result.suggestions.map((suggestion) => (
                    <Button key={suggestion} size="small" onClick={() => setQuestion(suggestion)}>{suggestion}</Button>
                  ))}
                </Space>
              )}
            </Space>
          )}
        />
      )}

      {result?.plan && (
        <>
          <Card
            style={{ marginBottom: 16 }}
            title={(
              <Space wrap>
                <span>{t('analytics.plan')}</span>
                <Tag color={result.plan.source === 'metric' ? 'green' : 'gold'}>
                  {t(SOURCE_LABEL_KEYS[result.plan.source])}
                </Tag>
                <Tag>{t(CONFIDENCE_LABEL_KEYS[result.plan.confidence])}</Tag>
                {result.plan.metricCode && <Text code>{result.plan.metricCode}</Text>}
              </Space>
            )}
            extra={(
              <Space>
                <Button icon={<SaveOutlined />} onClick={openSave}>{t('analytics.saveView')}</Button>
                {result.rows == null && <Button loading={loading} onClick={() => void ask(false)}>{t('analytics.ask')}</Button>}
              </Space>
            )}
          >
            {result.plan.warnings.length > 0 && (
              <Alert
                type="warning"
                showIcon
                style={{ marginBottom: 12 }}
                description={result.plan.warnings.join(' ')}
              />
            )}
            <Descriptions size="small" column={4} style={{ marginBottom: 12 }}>
              <Descriptions.Item label={t('analytics.object')}>
                {result.plan.objectName} <Text code>{result.plan.objectCode}</Text>
              </Descriptions.Item>
              <Descriptions.Item label={t('analytics.aggregation')}>
                {result.plan.aggregation}
              </Descriptions.Item>
              <Descriptions.Item label={t('analytics.metric')}>
                {result.plan.metricCode || t('analytics.source.inferred')}
              </Descriptions.Item>
              <Descriptions.Item label={t('analytics.confidence')}>
                {t(CONFIDENCE_LABEL_KEYS[result.plan.confidence])}
              </Descriptions.Item>
            </Descriptions>
            <Card
              size="small"
              title={<Space>{t('analytics.sql')}<Tag color="blue">只读查询</Tag></Space>}
              style={{ marginBottom: 12 }}
            >
              <Paragraph copyable style={{ marginBottom: 0 }}>
                <pre style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-word', fontSize: 12 }}>{result.plan.sql}</pre>
              </Paragraph>
              {result.plan.parameters.length > 0 && (
                <Text type="secondary" style={{ fontSize: 12 }}>{t('analytics.parameters')}: {JSON.stringify(result.plan.parameters)}</Text>
              )}
              {result.plan.permissionFilterExpression && (
                <Paragraph style={{ margin: '8px 0 0' }}>
                  <Text type="secondary">{t('analytics.permissionFilter')}: </Text>
                  <Text code>{result.plan.permissionFilterExpression}</Text>
                </Paragraph>
              )}
              {result.plan.filterExpression && (
                <Paragraph style={{ margin: '8px 0 0' }}>
                  <Text type="secondary">{t('analytics.filter')}: </Text>
                  <Text code>{result.plan.filterExpression}</Text>
                </Paragraph>
              )}
            </Card>
          </Card>

          {result.rows != null && (
            <>
              {result.chart && <div style={{ marginBottom: 16 }}><ChartView spec={result.chart} t={t} /></div>}
              <Card
                title={t('analytics.results')}
                extra={<Text type="secondary">{t('analytics.rows', { count: result.rowCount ?? 0 })}</Text>}
              >
                {result.truncated && <Alert type="warning" showIcon title={t('analytics.truncated')} style={{ marginBottom: 12 }} />}
                {result.rows.length === 0
                  ? <Empty description={t('analytics.noResults')} />
                  : <Table size="small" rowKey={(_, index) => String(index)} dataSource={result.rows} columns={resultColumns} pagination={false} scroll={{ x: true }} />}
              </Card>
            </>
          )}
        </>
      )}

      <Card
        style={{ marginTop: 16 }}
        title={t('analytics.savedViews')}
        extra={(
          <Button icon={<ReloadOutlined />} onClick={() => void ontologyApi.listAnalyticsBookmarks(ontologyId).then(setBookmarks)}>
            {t('shell.common.refresh')}
          </Button>
        )}
      >
        <Paragraph type="secondary">{t('analytics.savedViewsHint')}</Paragraph>
        {bookmarks.length === 0 ? <Empty description={t('analytics.savedViewsEmpty')} /> : (
          <Table
            size="small"
            rowKey="id"
            dataSource={bookmarks}
            pagination={false}
            columns={[
              { title: t('analytics.viewName'), dataIndex: 'name', key: 'name', render: (value: string) => <Text strong>{value}</Text> },
              { title: t('analytics.chartType'), dataIndex: 'chartType', key: 'chartType', render: (value: AnalyticsChartType) => <Tag>{chartLabel(value, t)}</Tag> },
              { title: t('analytics.metric'), dataIndex: 'metricCode', key: 'metricCode', render: (value: string) => value || '—' },
              { title: t('analytics.createdBy'), dataIndex: 'createdBy', key: 'createdBy' },
              { title: t('analytics.updatedAt'), dataIndex: 'updatedAt', key: 'updatedAt' },
              {
                title: t('shell.common.actions'),
                key: 'actions',
                render: (_: unknown, row: AnalyticsBookmark) => (
                  <Space>
                    <Button size="small" type="link" onClick={() => void runSaved(row)}>{t('analytics.run')}</Button>
                    <Popconfirm
                      title={t('analytics.deleteConfirm', { name: row.name })}
                      okText={t('analytics.delete')}
                      cancelText={t('analytics.cancel')}
                      onConfirm={() => void removeSaved(row)}
                    >
                      <Button size="small" type="link" danger>{t('analytics.delete')}</Button>
                    </Popconfirm>
                  </Space>
                ),
              },
            ]}
          />
        )}
      </Card>

      <Modal
        open={saveOpen}
        title={t('analytics.saveTitle')}
        onCancel={() => setSaveOpen(false)}
        onOk={() => form.submit()}
        okText={t('analytics.save')}
        cancelText={t('analytics.cancel')}
        confirmLoading={saving}
      >
        <Form form={form} layout="vertical" onFinish={save}>
          <Form.Item name="name" label={t('analytics.viewName')} rules={[{ required: true, message: t('analytics.viewName') }]}>
            <Input maxLength={255} placeholder={t('analytics.viewNamePlaceholder')} />
          </Form.Item>
          <Form.Item name="chartType" label={t('analytics.chartType')}>
            <Select options={CHART_TYPES.map((value) => ({ value, label: chartLabel(value, t) }))} />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
};

export default AnalyticsPage;
