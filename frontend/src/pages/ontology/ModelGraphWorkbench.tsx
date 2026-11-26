import React, { useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Divider,
  Empty,
  Input,
  Row,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
} from 'antd';
import { SearchOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';

import { CARDINALITY, RELATION_KIND } from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import type {
  BusinessAttribute,
  BusinessObject,
  BusinessRelation,
  OntologyDetail,
} from '../../types';
import ModelEditor from './ModelEditor';

const { Text } = Typography;

const NODE_WIDTH = 196;
const NODE_HEIGHT = 78;
const CANVAS_WIDTH = 1040;

interface PlacedObject {
  object: BusinessObject;
  x: number;
  y: number;
  degree: number;
}

interface GraphSize {
  width: number;
  height: number;
}

const seededRandom = (seed: number) => {
  let state = seed || 1;
  return () => {
    state = (state * 1664525 + 1013904223) % 4294967296;
    return state / 4294967296;
  };
};

function canvasHeight(count: number): number {
  if (count <= 6) return 540;
  return Math.max(620, Math.min(1180, 220 + Math.ceil(count / 3) * 170));
}

/**
 * A deterministic layout for editable cards.
 *
 * The read-only graph page uses force-only circles. This workbench uses the same attraction
 * and repulsion, but the cards are much larger, so the clamps keep a card's full body inside
 * the canvas -- a node whose controls are half outside the SVG cannot be selected.
 */
function layout(
  objects: BusinessObject[],
  relations: BusinessRelation[],
  size: GraphSize,
): PlacedObject[] {
  const random = seededRandom(objects.length * 7919 + relations.length * 104729);
  const centerX = size.width / 2;
  const centerY = size.height / 2;
  const radius = Math.min(size.width, size.height) * 0.31;
  const degree = new Map<string, number>();
  for (const relation of relations) {
    const source = objects.find((item) => item.id === relation.sourceObjectId);
    const target = objects.find((item) => item.id === relation.targetObjectId);
    if (source) degree.set(source.code, (degree.get(source.code) ?? 0) + 1);
    if (target) degree.set(target.code, (degree.get(target.code) ?? 0) + 1);
  }
  const placed: PlacedObject[] = objects.map((object, index) => {
    const angle = (index / Math.max(objects.length, 1)) * Math.PI * 2;
    return {
      object,
      x: centerX + Math.cos(angle) * radius + (random() - 0.5) * 70,
      y: centerY + Math.sin(angle) * radius * 0.76 + (random() - 0.5) * 70,
      degree: degree.get(object.code) ?? 0,
    };
  });
  const indexByCode = new Map(placed.map((node, index) => [node.object.code, index]));
  const links = relations
    .map((relation) => {
      const sourceCode = objects.find((item) => item.id === relation.sourceObjectId)?.code;
      const targetCode = objects.find((item) => item.id === relation.targetObjectId)?.code;
      return {
        source: sourceCode == null ? undefined : indexByCode.get(sourceCode),
        target: targetCode == null ? undefined : indexByCode.get(targetCode),
      };
    })
    .filter(
      (link): link is { source: number; target: number } =>
        link.source !== undefined && link.target !== undefined && link.source !== link.target,
    );

  const iterations = 300;
  const horizontalPadding = NODE_WIDTH / 2 + 22;
  const verticalPadding = NODE_HEIGHT / 2 + 22;
  for (let step = 0; step < iterations; step += 1) {
    const cooling = 1 - step / iterations;
    for (let i = 0; i < placed.length; i += 1) {
      for (let j = i + 1; j < placed.length; j += 1) {
        const dx = placed[j].x - placed[i].x;
        const dy = placed[j].y - placed[i].y;
        const distance = Math.max(Math.hypot(dx, dy), 40);
        // Repulsion radius is larger than the circle preview because a card is a rectangle.
        const force = (24000 * cooling) / (distance * distance);
        const fx = (dx / distance) * force;
        const fy = (dy / distance) * force;
        placed[i].x -= fx;
        placed[i].y -= fy;
        placed[j].x += fx;
        placed[j].y += fy;
      }
    }
    for (const link of links) {
      const source = placed[link.source];
      const target = placed[link.target];
      const dx = target.x - source.x;
      const dy = target.y - source.y;
      const distance = Math.max(Math.hypot(dx, dy), 1);
      const force = (distance - 235) * 0.008 * cooling;
      const fx = (dx / distance) * force;
      const fy = (dy / distance) * force;
      source.x += fx;
      source.y += fy;
      target.x -= fx;
      target.y -= fy;
    }
    for (const node of placed) {
      node.x += (centerX - node.x) * 0.0035 * cooling;
      node.y += (centerY - node.y) * 0.0035 * cooling;
      node.x = Math.min(size.width - horizontalPadding, Math.max(horizontalPadding, node.x));
      node.y = Math.min(size.height - verticalPadding, Math.max(verticalPadding, node.y));
    }
  }
  return placed;
}

function cardBoundary(
  from: { x: number; y: number },
  to: { x: number; y: number },
  towards: boolean,
): { x: number; y: number } {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const length = Math.max(Math.hypot(dx, dy), 1);
  const ux = dx / length;
  const uy = dy / length;
  const scale = Math.min(
    (NODE_WIDTH / 2) / Math.max(Math.abs(ux), 0.0001),
    (NODE_HEIGHT / 2) / Math.max(Math.abs(uy), 0.0001),
  );
  const distance = towards ? scale + 7 : scale;
  return { x: from.x + ux * distance, y: from.y + uy * distance };
}

function relationColor(relation: BusinessRelation): string {
  if (relation.relationKind === 'composition') return '#1677ff';
  if (relation.relationKind === 'aggregation') return '#13a8a8';
  return '#8c9bb0';
}

const ModelGraphWorkbench: React.FC<{
  detail: OntologyDetail;
  editable: boolean;
  onChanged: () => Promise<void>;
}> = ({ detail, editable, onChanged }) => {
  const t = useT();
  const label = useLabel();
  const navigate = useNavigate();
  const [search, setSearch] = useState('');
  const [issuesOnly, setIssuesOnly] = useState(false);
  const [selectedObjectCode, setSelectedObjectCode] = useState<string | null>(
    detail.objects[0]?.code ?? null,
  );
  const [selectedRelationId, setSelectedRelationId] = useState<number | null>(null);
  const [hoveredNode, setHoveredNode] = useState<string | null>(null);
  const [hoveredEdge, setHoveredEdge] = useState<number | null>(null);

  const height = canvasHeight(detail.objects.length);
  const positioned = useMemo(
    () => layout(detail.objects, detail.relations, { width: CANVAS_WIDTH, height }),
    [detail.objects, detail.relations, height],
  );
  const byCode = useMemo(
    () => new Map(positioned.map((node) => [node.object.code, node])),
    [positioned],
  );
  const byId = useMemo(
    () => new Map(detail.objects.map((object) => [object.id, object])),
    [detail.objects],
  );
  const attributesByObject = useMemo(() => {
    const map = new Map<string, BusinessAttribute[]>();
    for (const attribute of detail.attributes) {
      const rows = map.get(attribute.objectCode) ?? [];
      rows.push(attribute);
      map.set(attribute.objectCode, rows);
    }
    return map;
  }, [detail.attributes]);
  const rulesByObject = useMemo(() => {
    const map = new Map<string, number>();
    for (const rule of detail.rules) {
      map.set(rule.scopeObjectCode, (map.get(rule.scopeObjectCode) ?? 0) + 1);
    }
    return map;
  }, [detail.rules]);

  const unbound = useMemo(
    () => detail.objects.filter((object) => !object.sourceTable),
    [detail.objects],
  );
  const isolated = useMemo(
    () => positioned.filter((node) => node.degree === 0),
    [positioned],
  );
  const issueCodes = useMemo(
    () => new Set([...unbound.map((object) => object.code), ...isolated.map((node) => node.object.code)]),
    [unbound, isolated],
  );
  const query = search.trim().toLowerCase();
  const matchesSearch = (object: BusinessObject) =>
    !query
    || object.code.toLowerCase().includes(query)
    || object.name.toLowerCase().includes(query)
    || object.sourceTable.toLowerCase().includes(query);
  const visibleCodes = useMemo(() => {
    const codes = new Set(
      detail.objects
        .filter((object) => matchesSearch(object) && (!issuesOnly || issueCodes.has(object.code)))
        .map((object) => object.code),
    );
    return codes;
    // `matchesSearch` closes over `query`; both are covered by the dependencies below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail.objects, issueCodes, issuesOnly, query]);

  const selectedObject = selectedObjectCode
    ? detail.objects.find((object) => object.code === selectedObjectCode) ?? null
    : null;
  const selectedRelation = selectedRelationId == null
    ? null
    : detail.relations.find((relation) => relation.id === selectedRelationId) ?? null;
  const selectedObjectAttributes = selectedObject
    ? attributesByObject.get(selectedObject.code) ?? []
    : [];
  const selectedObjectRelations = selectedObject
    ? detail.relations.filter(
      (relation) => relation.sourceObjectId === selectedObject.id || relation.targetObjectId === selectedObject.id,
    )
    : [];

  const selectObject = (object: BusinessObject) => {
    setSelectedObjectCode(object.code);
    setSelectedRelationId(null);
  };
  const selectRelation = (relation: BusinessRelation) => {
    setSelectedRelationId(relation.id);
    setSelectedObjectCode(null);
  };

  if (detail.objects.length === 0) {
    return (
      <Card title={t('graph.workbenchTitle')}>
        <Empty description={t('graph.workbenchEmpty')}>
          {editable && <ModelEditor kind="objects" detail={detail} onChanged={onChanged} />}
        </Empty>
      </Card>
    );
  }

  return (
    <Card
      title={t('graph.workbenchTitle')}
      extra={editable ? <ModelEditor kind="objects" detail={detail} onChanged={onChanged} /> : null}
    >
      <Typography.Paragraph type="secondary">{t('graph.workbenchSubtitle')}</Typography.Paragraph>
      {!editable && <Alert type="info" showIcon title={t('graph.workbenchReadOnly')} style={{ marginBottom: 12 }} />}
      <Space wrap style={{ marginBottom: 12 }}>
        <Input
          allowClear
          prefix={<SearchOutlined />}
          placeholder={t('graph.workbenchSearch')}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          style={{ width: 300 }}
        />
        <Space size={6}>
          <Text type="secondary">{t('graph.workbenchIssuesOnly')}</Text>
          <Switch checked={issuesOnly} onChange={setIssuesOnly} />
        </Space>
        <Tag color="blue">{detail.objects.length} {t('graph.statObjects')}</Tag>
        <Tag>{detail.relations.length} {t('graph.statRelations')}</Tag>
      </Space>
      <Row gutter={[16, 16]}>
        <Col xs={24} xl={15}>
          <Card size="small" styles={{ body: { padding: 8 } }}>
            <svg
              viewBox={`0 0 ${CANVAS_WIDTH} ${height}`}
              style={{ width: '100%', height: 'auto', display: 'block', background: '#f8fbff', borderRadius: 8 }}
              role="img"
              aria-label={t('graph.ariaLabel', {
                name: detail.ontology.name,
                objects: detail.objects.length,
                relations: detail.relations.length,
              })}
            >
              <defs>
                <marker id="workbench-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                  <path d="M 0 0 L 10 5 L 0 10 z" fill="#8c9bb0" />
                </marker>
                <pattern id="workbench-grid" width="24" height="24" patternUnits="userSpaceOnUse">
                  <circle cx="1" cy="1" r="0.7" fill="#dbe7f5" />
                </pattern>
              </defs>
              <rect width={CANVAS_WIDTH} height={height} fill="url(#workbench-grid)" opacity={0.8} />
              {detail.relations.map((relation, relationIndex) => {
                const sourceObject = byId.get(relation.sourceObjectId);
                const targetObject = byId.get(relation.targetObjectId);
                if (!sourceObject || !targetObject) return null;
                const source = byCode.get(sourceObject.code);
                const target = byCode.get(targetObject.code);
                if (!source || !target) return null;
                const visible = visibleCodes.has(sourceObject.code) || visibleCodes.has(targetObject.code);
                if (!visible) return null;
                const active = selectedRelationId === relation.id || hoveredEdge === relation.id
                  || hoveredNode === sourceObject.code || hoveredNode === targetObject.code;
                const color = active ? '#1677ff' : relationColor(relation);
                if (sourceObject.code === targetObject.code) {
                  const x = source.x + NODE_WIDTH / 2 - 12;
                  const y = source.y - NODE_HEIGHT / 2;
                  return (
                    <g key={relation.id}>
                      <path
                        d={`M ${x} ${y} C ${x + 74} ${y - 72}, ${x - 74} ${y - 72}, ${x - 34} ${y}`}
                        fill="none"
                        stroke={color}
                        strokeWidth={active ? 2.4 : 1.4}
                        markerEnd="url(#workbench-arrow)"
                      />
                      <path
                        d={`M ${x} ${y} C ${x + 74} ${y - 72}, ${x - 74} ${y - 72}, ${x - 34} ${y}`}
                        fill="none"
                        stroke="transparent"
                        strokeWidth={16}
                        style={{ cursor: 'pointer' }}
                        onClick={() => selectRelation(relation)}
                        onMouseEnter={() => setHoveredEdge(relation.id)}
                        onMouseLeave={() => setHoveredEdge(null)}
                      />
                      {active && (
                        <text x={source.x} y={y - 58} fontSize={11} fill="#1677ff" textAnchor="middle">
                          {relation.name || relation.code} · {t('graph.workbenchSelfLoop')}
                        </text>
                      )}
                    </g>
                  );
                }
                const start = cardBoundary(source, target, true);
                const end = cardBoundary(target, source, true);
                const dx = end.x - start.x;
                const dy = end.y - start.y;
                const length = Math.max(Math.hypot(dx, dy), 1);
                const bend = (relationIndex % 2 === 0 ? 1 : -1) * Math.min(28, length * 0.12);
                const mx = (start.x + end.x) / 2 - (dy / length) * bend;
                const my = (start.y + end.y) / 2 + (dx / length) * bend;
                const path = `M ${start.x} ${start.y} Q ${mx} ${my} ${end.x} ${end.y}`;
                return (
                  <g key={relation.id}>
                    <path
                      d={path}
                      fill="none"
                      stroke={color}
                      strokeWidth={active ? 2.4 : 1.4}
                      markerEnd="url(#workbench-arrow)"
                    />
                    <path
                      d={path}
                      fill="none"
                      stroke="transparent"
                      strokeWidth={16}
                      style={{ cursor: 'pointer' }}
                      onClick={() => selectRelation(relation)}
                      onMouseEnter={() => setHoveredEdge(relation.id)}
                      onMouseLeave={() => setHoveredEdge(null)}
                    />
                    {active && (
                      <text x={mx} y={my - 6} fontSize={11} fill={color} textAnchor="middle">
                        {relation.name || relation.code}
                      </text>
                    )}
                  </g>
                );
              })}
              {positioned.map((node) => {
                const object = node.object;
                const visible = visibleCodes.has(object.code);
                const selected = selectedObjectCode === object.code;
                const hovered = hoveredNode === object.code;
                const issue = issueCodes.has(object.code);
                return (
                  <g
                    key={object.code}
                    opacity={visible ? 1 : 0.16}
                    style={{ cursor: 'pointer' }}
                    role="button"
                    aria-label={`${object.name} (${object.code})`}
                    onClick={() => selectObject(object)}
                    onMouseEnter={() => setHoveredNode(object.code)}
                    onMouseLeave={() => setHoveredNode(null)}
                  >
                    <rect
                      x={node.x - NODE_WIDTH / 2}
                      y={node.y - NODE_HEIGHT / 2}
                      width={NODE_WIDTH}
                      height={NODE_HEIGHT}
                      rx={11}
                      fill={selected ? '#e6f4ff' : '#ffffff'}
                      stroke={selected ? '#1677ff' : issue ? '#fa8c16' : hovered ? '#69b1ff' : '#d6e4f5'}
                      strokeWidth={selected || hovered ? 2 : 1.2}
                    />
                    <rect
                      x={node.x - NODE_WIDTH / 2}
                      y={node.y - NODE_HEIGHT / 2}
                      width={5}
                      height={NODE_HEIGHT}
                      rx={2.5}
                      fill={issue ? '#fa8c16' : '#1677ff'}
                    />
                    <text x={node.x - NODE_WIDTH / 2 + 16} y={node.y - 17} fontSize={13} fontWeight={600} fill="#1f2937">
                      {object.name.length > 16 ? `${object.name.slice(0, 16)}…` : object.name}
                    </text>
                    <text x={node.x - NODE_WIDTH / 2 + 16} y={node.y + 3} fontSize={11} fill="#64748b">
                      {object.code}
                    </text>
                    <text x={node.x - NODE_WIDTH / 2 + 16} y={node.y + 23} fontSize={11} fill={object.sourceTable ? '#64748b' : '#cf1322'}>
                      {object.sourceTable || t('graph.nodeUnbound')}
                    </text>
                    <circle cx={node.x + NODE_WIDTH / 2 - 18} cy={node.y - NODE_HEIGHT / 2 + 16} r={11} fill="#f0f5ff" />
                    <text x={node.x + NODE_WIDTH / 2 - 18} y={node.y - NODE_HEIGHT / 2 + 20} fontSize={10} fill="#1677ff" textAnchor="middle">
                      {node.degree}
                    </text>
                  </g>
                );
              })}
            </svg>
          </Card>
        </Col>
        <Col xs={24} xl={9}>
          {selectedObject ? (
            <Space orientation="vertical" style={{ width: '100%' }} size={12}>
              <Card
                size="small"
                title={<Space><Text strong>{selectedObject.name}</Text><Tag>{selectedObject.code}</Tag></Space>}
                extra={editable ? <ModelEditor kind="objects" detail={detail} element={selectedObject} onChanged={onChanged} /> : null}
              >
                <Descriptions size="small" column={1}>
                  <Descriptions.Item label={t('graph.nodeSourceTable')}>
                    {selectedObject.sourceTable || <Text type="danger">{t('graph.nodeUnbound')}</Text>}
                  </Descriptions.Item>
                  <Descriptions.Item label={t('graph.nodeAttributes')}>{selectedObjectAttributes.length}</Descriptions.Item>
                  <Descriptions.Item label={t('graph.nodeRules')}>{rulesByObject.get(selectedObject.code) ?? 0}</Descriptions.Item>
                  <Descriptions.Item label={t('graph.nodeDegree')}>{selectedObjectRelations.length}</Descriptions.Item>
                  {selectedObject.description && (
                    <Descriptions.Item label={t('ontology.description')}>{selectedObject.description}</Descriptions.Item>
                  )}
                </Descriptions>
                <Button
                  size="small"
                  style={{ marginTop: 8 }}
                  onClick={() => navigate(`/ontology/${detail.ontology.id}/objects/${selectedObject.code}`)}
                >
                  {t('graph.workbenchOpenObject')}
                </Button>
                {editable && (
                  <Space wrap style={{ marginTop: 8 }}>
                    <ModelEditor
                      kind="attributes"
                      detail={detail}
                      defaults={{ objectId: selectedObject.id }}
                      triggerLabel={t('graph.workbenchAddAttribute')}
                      onChanged={onChanged}
                    />
                    <ModelEditor
                      kind="relations"
                      detail={detail}
                      defaults={{ sourceObjectId: selectedObject.id }}
                      triggerLabel={t('graph.workbenchAddRelation')}
                      onChanged={onChanged}
                    />
                  </Space>
                )}
              </Card>
              <Card size="small" title={t('graph.workbenchAttributes')}>
                {selectedObjectAttributes.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('graph.workbenchNoAttributes')} />
                ) : (
                  <Table<BusinessAttribute>
                    size="small"
                    rowKey="id"
                    pagination={false}
                    dataSource={selectedObjectAttributes}
                    columns={[
                      { title: t('ontology.code'), dataIndex: 'code', key: 'code', render: (value: string) => <Text code>{value}</Text> },
                      { title: t('ontology.dataType'), dataIndex: 'dataType', key: 'dataType', render: (value: string) => <Tag>{value}</Tag> },
                      ...(editable ? [{
                        title: t('ontology.modelActions'),
                        key: 'actions',
                        render: (_: unknown, row: BusinessAttribute) => row.derived ? (
                          <Text type="secondary">{t('ontology.modelDerivedHint')}</Text>
                        ) : (
                          <ModelEditor kind="attributes" detail={detail} element={row} onChanged={onChanged} />
                        ),
                      }] : []),
                    ]}
                  />
                )}
              </Card>
              <Card size="small" title={t('graph.workbenchRelations')}>
                {selectedObjectRelations.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('graph.workbenchNoRelations')} />
                ) : (
                  <Table<BusinessRelation>
                    size="small"
                    rowKey="id"
                    pagination={false}
                    dataSource={selectedObjectRelations}
                    columns={[
                      {
                        title: t('graph.workbenchSelectRelation'),
                        key: 'relation',
                        render: (_: unknown, row) => {
                          const source = byId.get(row.sourceObjectId);
                          const target = byId.get(row.targetObjectId);
                          return (
                            <ButtonLikeLink onClick={() => selectRelation(row)}>
                              {source?.code ?? '?'} → {target?.code ?? '?'}
                            </ButtonLikeLink>
                          );
                        },
                      },
                      { title: t('ontology.type'), dataIndex: 'relationKind', key: 'relationKind', render: (value: string) => <Tag>{label(RELATION_KIND, value)}</Tag> },
                    ]}
                  />
                )}
              </Card>
            </Space>
          ) : selectedRelation ? (
            <Space orientation="vertical" style={{ width: '100%' }} size={12}>
              <Card
                size="small"
                title={<Space><Text strong>{selectedRelation.name || selectedRelation.code}</Text><Tag>{selectedRelation.code}</Tag></Space>}
                extra={editable ? <ModelEditor kind="relations" detail={detail} element={selectedRelation} onChanged={onChanged} /> : null}
              >
                <Descriptions size="small" column={1}>
                  <Descriptions.Item label={t('ontology.modelSourceObject')}>
                    {byId.get(selectedRelation.sourceObjectId)?.name ?? selectedRelation.sourceObjectId}
                  </Descriptions.Item>
                  <Descriptions.Item label={t('ontology.targetObject')}>
                    {byId.get(selectedRelation.targetObjectId)?.name ?? selectedRelation.targetObjectId}
                  </Descriptions.Item>
                  <Descriptions.Item label={t('ontology.type')}>
                    <Tag>{label(RELATION_KIND, selectedRelation.relationKind)}</Tag>
                  </Descriptions.Item>
                  <Descriptions.Item label={t('ontology.modelCardinality')}>
                    {label(CARDINALITY, selectedRelation.cardinality)}
                  </Descriptions.Item>
                  <Descriptions.Item label={t('graph.workbenchForeignKey', { key: selectedRelation.sourceForeignKey || '—' })}>
                    {selectedRelation.optional ? t('graph.workbenchOptional') : t('graph.workbenchRequired')}
                  </Descriptions.Item>
                </Descriptions>
              </Card>
              <Card size="small" title={t('graph.workbenchEditRelation')}>
                <Text type="secondary">{t('graph.workbenchSelectHint')}</Text>
              </Card>
            </Space>
          ) : (
            <Space orientation="vertical" style={{ width: '100%' }} size={12}>
              <Card size="small">
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('graph.workbenchSelectHint')} />
              </Card>
              <Card size="small" title={t('graph.workbenchIssues')}>
                {unbound.length === 0 && isolated.length === 0 ? (
                  <Text type="secondary">{t('graph.workbenchNoIssues')}</Text>
                ) : (
                  <Space orientation="vertical" size={6}>
                    {unbound.map((object) => (
                      <Tag key={`unbound-${object.code}`} color="red">{object.code} · {t('graph.nodeUnbound')}</Tag>
                    ))}
                    {isolated.map((node) => (
                      <Tag key={`isolated-${node.object.code}`} color="orange">
                        {node.object.code} · {t('graph.isolatedTitle')}
                      </Tag>
                    ))}
                  </Space>
                )}
              </Card>
            </Space>
          )}
        </Col>
      </Row>
      {visibleCodes.size === 0 && query && (
        <Divider><Text type="secondary">{t('graph.workbenchNoMatch')}</Text></Divider>
      )}
    </Card>
  );
};

/**
 * A button-shaped link inside an SVG-heavy panel.
 *
 * antd's `Button type="link"` is 32px tall and carries a focus ring; a table whose row height
 * is decided by one such button looks like a toolbar. This keeps the interaction and the
 * keyboard semantics without the box.
 */
const ButtonLikeLink: React.FC<{ onClick: () => void; children: React.ReactNode }> = ({ onClick, children }) => (
  <button
    type="button"
    onClick={onClick}
    style={{
      border: 0,
      background: 'none',
      padding: 0,
      color: '#1677ff',
      cursor: 'pointer',
      font: 'inherit',
    }}
  >
    {children}
  </button>
);

export default ModelGraphWorkbench;
