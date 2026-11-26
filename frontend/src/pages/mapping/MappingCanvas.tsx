import React, { useEffect, useMemo, useState } from 'react';
import { Empty, Select, Space, Typography } from 'antd';

import { useT } from '../../i18n/locale';
import type { SemanticMapping } from '../../types';

const { Text } = Typography;

const WIDTH = 1040;
const CARD_WIDTH = 292;
const ROW_HEIGHT = 28;
const HEADER_HEIGHT = 38;
const GROUP_GAP = 16;
const TOP = 18;
const LEFT_X = 20;
const RIGHT_X = WIDTH - CARD_WIDTH - 20;

interface Row {
  key: string;
  label: string;
  mappingIds: number[];
}

interface Group {
  key: string;
  label: string;
  rows: Row[];
  count: number;
}

interface PlacedRow extends Row {
  x: number;
  y: number;
  groupLabel: string;
}

interface PlacedGroup extends Group {
  x: number;
  y: number;
  height: number;
  rows: Array<Row & { y: number }>;
}

function truncate(value: string, length: number): string {
  return value.length > length ? `${value.slice(0, length)}…` : value;
}

function buildGroups(
  mappings: SemanticMapping[],
  side: 'source' | 'target',
): Group[] {
  const groups = new Map<string, Map<string, Row>>();
  for (const mapping of mappings) {
    const groupKey = side === 'source'
      ? mapping.sourceTable || '—'
      : mapping.targetObjectCode || '—';
    const rowKey = side === 'source'
      ? mapping.sourceColumn || '__table__'
      : mapping.targetAttributeCode || '__object__';
    const label = side === 'source'
      ? mapping.sourceColumn || ''
      : mapping.targetAttributeCode || '';
    const rows = groups.get(groupKey) ?? new Map<string, Row>();
    const row = rows.get(rowKey) ?? { key: rowKey, label, mappingIds: [] };
    row.mappingIds.push(mapping.id);
    rows.set(rowKey, row);
    groups.set(groupKey, rows);
  }
  return [...groups.entries()]
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([key, rows]) => ({
      key,
      label: key,
      rows: [...rows.values()].sort((left, right) => left.label.localeCompare(right.label)),
      count: [...rows.values()].reduce((total, row) => total + row.mappingIds.length, 0),
    }));
}

function placeGroups(groups: Group[], x: number): {
  groups: PlacedGroup[];
  rowPositions: Map<string, PlacedRow>;
  height: number;
} {
  let y = TOP;
  const rowPositions = new Map<string, PlacedRow>();
  const placed = groups.map((group) => {
    const height = HEADER_HEIGHT + Math.max(group.rows.length, 1) * ROW_HEIGHT;
    const rows = group.rows.map((row, index) => {
      const rowY = y + HEADER_HEIGHT + index * ROW_HEIGHT + ROW_HEIGHT / 2;
      rowPositions.set(`${group.key}\u0000${row.key}`, { ...row, x, y: rowY, groupLabel: group.label });
      return { ...row, y: rowY };
    });
    const result: PlacedGroup = { ...group, x, y, height, rows };
    y += height + GROUP_GAP;
    return result;
  });
  return { groups: placed, rowPositions, height: y + TOP };
}

function statusColor(status: string): string {
  if (status === 'confirmed') return '#52c41a';
  if (status === 'pending') return '#faad14';
  return '#bfbfbf';
}

/**
 * A large mapping set is a hairball, not an overview.
 *
 * Above two dozen edges the first frame groups by one source table -- the largest -- and the
 * filter above the canvas says which one. The alternative was a screenshot of eighty crossing
 * curves in which no individual mapping could be read, which is a picture of the problem
 * rather than a tool for reviewing it.
 */
function defaultTableFilter(mappings: SemanticMapping[]): string {
  if (mappings.length <= 24) return '__all__';
  const counts = new Map<string, number>();
  for (const mapping of mappings) {
    if (mapping.sourceTable) counts.set(mapping.sourceTable, (counts.get(mapping.sourceTable) ?? 0) + 1);
  }
  return [...counts.entries()].sort((left, right) => right[1] - left[1])[0]?.[0] ?? '__all__';
}

const MappingCanvas: React.FC<{
  mappings: SemanticMapping[];
  selectedId?: number | null;
  onSelect?: (mapping: SemanticMapping) => void;
}> = ({ mappings, selectedId, onSelect }) => {
  const t = useT();
  const [tableFilter, setTableFilter] = useState<string>(() => defaultTableFilter(mappings));
  const [filterChosen, setFilterChosen] = useState(false);
  const [objectFilter, setObjectFilter] = useState<string>('__all__');
  const [statusFilter, setStatusFilter] = useState<string>('__all__');
  const sourceTables = useMemo(
    () => [...new Set(mappings.map((mapping) => mapping.sourceTable).filter(Boolean))].sort(),
    [mappings],
  );
  const targetObjects = useMemo(
    () => [...new Set(mappings.map((mapping) => mapping.targetObjectCode).filter(Boolean))].sort(),
    [mappings],
  );
  useEffect(() => {
    const tableStillExists = tableFilter === '__all__' || sourceTables.includes(tableFilter);
    if (!filterChosen || !tableStillExists) {
      setTableFilter(defaultTableFilter(mappings));
      if (!tableStillExists) setFilterChosen(false);
    }
  }, [mappings, filterChosen, sourceTables, tableFilter]);
  const visibleMappings = useMemo(
    () => mappings.filter((mapping) => (
      (tableFilter === '__all__' || mapping.sourceTable === tableFilter)
      && (objectFilter === '__all__' || mapping.targetObjectCode === objectFilter)
      && (statusFilter === '__all__' || mapping.status === statusFilter)
    )),
    [mappings, tableFilter, objectFilter, statusFilter],
  );
  const leftGroups = useMemo(() => buildGroups(visibleMappings, 'source'), [visibleMappings]);
  const rightGroups = useMemo(() => buildGroups(visibleMappings, 'target'), [visibleMappings]);
  const left = useMemo(() => placeGroups(leftGroups, LEFT_X), [leftGroups]);
  const right = useMemo(() => placeGroups(rightGroups, RIGHT_X), [rightGroups]);
  const height = Math.max(left.height, right.height);
  const positions = useMemo(() => {
    const all = new Map(left.rowPositions);
    for (const [key, value] of right.rowPositions) all.set(`right:${key}`, value);
    return all;
  }, [left.rowPositions, right.rowPositions]);
  const pairOffsets = useMemo(() => {
    const counts = new Map<string, number>();
    const result = new Map<number, number>();
    for (const mapping of visibleMappings) {
      const key = `${mapping.sourceTable}\u0000${mapping.sourceColumn}\u0000${mapping.targetObjectCode}\u0000${mapping.targetAttributeCode}`;
      const index = counts.get(key) ?? 0;
      counts.set(key, index + 1);
      result.set(mapping.id, index);
    }
    return result;
  }, [visibleMappings]);

  if (mappings.length === 0) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('mapping.graphEmpty')} />;
  }

  return (
    <div>
      <Space wrap style={{ marginBottom: 8 }}>
        <Select
          size="small"
          style={{ minWidth: 180 }}
          value={tableFilter}
          onChange={(value) => { setFilterChosen(true); setTableFilter(value); }}
          options={[
            { value: '__all__', label: t('mapping.graphAllTables') },
            ...sourceTables.map((table) => ({ value: table, label: table })),
          ]}
        />
        <Select
          size="small"
          style={{ minWidth: 160 }}
          value={objectFilter}
          onChange={setObjectFilter}
          options={[
            { value: '__all__', label: t('mapping.graphAllObjects') },
            ...targetObjects.map((object) => ({ value: object, label: object })),
          ]}
        />
        <Select
          size="small"
          style={{ minWidth: 140 }}
          value={statusFilter}
          onChange={setStatusFilter}
          options={[
            { value: '__all__', label: t('mapping.graphAllStatuses') },
            { value: 'pending', label: t('mapping.graphPending') },
            { value: 'confirmed', label: t('mapping.graphConfirmed') },
            { value: 'rejected', label: t('mapping.graphRejected') },
          ]}
        />
        <Text type="secondary">{t('mapping.graphFilteredCount', { count: visibleMappings.length })}</Text>
      </Space>
      <div style={{ display: 'flex', gap: 16, marginBottom: 8, flexWrap: 'wrap' }}>
        <Text type="secondary">{t('mapping.graphFilterHint')}</Text>
      </div>
      {visibleMappings.length === 0 ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('mapping.graphEmpty')} />
      ) : (
      <div style={{ overflow: 'auto', maxHeight: 900, border: '1px solid #e6eef9', borderRadius: 8 }}>
        <svg
          viewBox={`0 0 ${WIDTH} ${height}`}
          style={{ width: '100%', minWidth: 860, height: 'auto', display: 'block', background: '#fbfdff' }}
          role="img"
          aria-label={t('mapping.graphTitle')}
        >
          <defs>
            <marker id="mapping-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#8c9bb0" />
            </marker>
          </defs>
          <text x={LEFT_X} y={12} fontSize={11} fill="#64748b">{t('mapping.graphSource')}</text>
          <text x={RIGHT_X} y={12} fontSize={11} fill="#64748b">{t('mapping.graphTarget')}</text>

          {[...left.groups, ...right.groups].map((group) => {
            const isLeft = group.x === LEFT_X;
            return (
              <g key={`${isLeft ? 'l' : 'r'}-${group.key}`}>
                <rect
                  x={group.x}
                  y={group.y}
                  width={CARD_WIDTH}
                  height={group.height}
                  rx={9}
                  fill="#ffffff"
                  stroke="#d6e4f5"
                  strokeWidth={1.1}
                />
                <rect
                  x={group.x}
                  y={group.y}
                  width={CARD_WIDTH}
                  height={HEADER_HEIGHT}
                  rx={9}
                  fill={isLeft ? '#eef5ff' : '#effaf5'}
                />
                <rect x={group.x} y={group.y + HEADER_HEIGHT - 8} width={CARD_WIDTH} height={8} fill={isLeft ? '#eef5ff' : '#effaf5'} />
                <text x={group.x + 12} y={group.y + 24} fontSize={12} fontWeight={600} fill="#1f2937">
                  {truncate(group.label, 28)}
                </text>
                <text x={group.x + CARD_WIDTH - 12} y={group.y + 24} fontSize={11} fill="#64748b" textAnchor="end">
                  {group.count}
                </text>
                {group.rows.length === 0 && (
                  <text x={group.x + 12} y={group.y + HEADER_HEIGHT + 18} fontSize={11} fill="#94a3b8">—</text>
                )}
                {group.rows.map((row, index) => (
                  <g
                    key={row.key}
                    style={{ cursor: onSelect ? 'pointer' : 'default' }}
                    onClick={() => {
                      const mapping = mappings.find((item) => row.mappingIds.includes(item.id));
                      if (mapping && onSelect) onSelect(mapping);
                    }}
                  >
                    <rect
                      x={group.x + 1}
                      y={row.y - ROW_HEIGHT / 2}
                      width={CARD_WIDTH - 2}
                      height={ROW_HEIGHT}
                      fill={index % 2 === 0 ? 'transparent' : '#f8fafc'}
                    />
                    <text x={group.x + 12} y={row.y + 4} fontSize={11} fill={row.label ? '#334155' : '#94a3b8'}>
                      {row.label
                        ? truncate(row.label, 30)
                        : (isLeft ? t('mapping.graphSourceColumnMissing') : t('mapping.graphTargetAttributeMissing'))}
                    </text>
                    <text x={group.x + CARD_WIDTH - 12} y={row.y + 4} fontSize={10} fill="#94a3b8" textAnchor="end">
                      {row.mappingIds.length}
                    </text>
                  </g>
                ))}
              </g>
            );
          })}

          {visibleMappings.map((mapping) => {
            const source = positions.get(`${mapping.sourceTable}\u0000${mapping.sourceColumn || '__table__'}`);
            const target = positions.get(`right:${mapping.targetObjectCode}\u0000${mapping.targetAttributeCode || '__object__'}`);
            if (!source || !target) return null;
            const pairIndex = pairOffsets.get(mapping.id) ?? 0;
            const offset = ((pairIndex % 5) - 2) * 3;
            const selected = selectedId === mapping.id;
            const color = selected ? '#1677ff' : statusColor(mapping.status);
            const startX = source.x + CARD_WIDTH;
            const endX = target.x;
            const startY = source.y + offset;
            const endY = target.y - offset;
            const distance = Math.max(endX - startX, 80);
            const path = `M ${startX} ${startY} C ${startX + distance * 0.45} ${startY}, ${endX - distance * 0.45} ${endY}, ${endX} ${endY}`;
            return (
              <g key={mapping.id}>
                <title>{t('mapping.graphEdgeLabel', {
                  source: `${mapping.sourceTable}${mapping.sourceColumn ? `.${mapping.sourceColumn}` : ''}`,
                  target: `${mapping.targetObjectCode}${mapping.targetAttributeCode ? `.${mapping.targetAttributeCode}` : ''}`,
                })}</title>
                <path
                  d={path}
                  fill="none"
                  stroke={color}
                  strokeWidth={selected ? 2.8 : 1.2}
                  opacity={selected ? 1 : 0.66}
                  markerEnd="url(#mapping-arrow)"
                />
                <path
                  d={path}
                  fill="none"
                  stroke="transparent"
                  strokeWidth={14}
                  style={{ cursor: onSelect ? 'pointer' : 'default' }}
                  onClick={() => onSelect?.(mapping)}
                />
                {selected && (
                  <text
                    x={(startX + endX) / 2}
                    y={(startY + endY) / 2 - 7}
                    fontSize={11}
                    fill="#1677ff"
                    textAnchor="middle"
                    style={{ paintOrder: 'stroke', stroke: '#fbfdff', strokeWidth: 4 }}
                  >
                    {mapping.targetObjectCode}.{mapping.targetAttributeCode || '*'}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      </div>
      )}
    </div>
  );
};

export default MappingCanvas;
