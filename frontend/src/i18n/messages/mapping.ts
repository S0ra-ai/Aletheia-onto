/**
 * mapping —— 页面：pages/mapping/MappingList.tsx
 *
 * 两种语言都在这里，页面通过 `t('mapping.…')` 取用。缺一个键会让 `t()` 渲染出
 * `⟦key⟧` 而不是空白——缺口在界面上就能看见，并由 tests/test_ui_messages.py 断言。
 */
import type { MessageEntry } from './shell';

export const mapping: Record<string, MessageEntry> = {
  'selection': { zh: '选择', en: 'Selection' },
  'select': { zh: '选择', en: 'Select' },
  'selectRow': { zh: '选择映射 {id}', en: 'Select mapping {id}' },
  'reviewed': { zh: '已审核', en: 'Reviewed' },
  'reviewAction': { zh: '审核', en: 'Review' },
  'reviewSelected': { zh: '审核所选 {count} 条', en: 'Review {count} selected' },
  'statusFilter': { zh: '筛选审核状态', en: 'Filter by review status' },
  'allStatuses': { zh: '全部状态', en: 'All statuses' },
  'refresh': { zh: '刷新', en: 'Refresh' },
  'frozen': { zh: '模型定义已冻结，映射仅供查看。需要调整时请派生新版本。', en: 'Model definitions are frozen. Mappings are read-only; derive a new version to make changes.' },
  'noFilteredMappings': { zh: '此状态下没有映射', en: 'No mappings in this status' },
  'sourceRef': { zh: '来源引用', en: 'Source reference' },
  'targetRef': { zh: '目标引用', en: 'Target reference' },
  'evidence': { zh: '映射证据与审核意见', en: 'Mapping evidence and review notes' },
  'noEvidence': { zh: '未提供证据', en: 'No evidence provided' },
  'reviewedAt': { zh: '审核时间', en: 'Review time' },
  'notReviewed': { zh: '尚未审核', en: 'Not reviewed yet' },
  'submitReview': { zh: '提交审核结论', en: 'Submit review' },
  'decision': { zh: '审核结论', en: 'Review decision' },
  'note': { zh: '审核意见（可选）', en: 'Review note (optional)' },
  'selectionScope': { zh: '仅审核所选 {count} 条待审映射', en: 'Review only the {count} selected pending mappings' },
  'allPendingScope': { zh: '审核此本体的全部待审映射，包括其他页，不受当前筛选限制。', en: 'Review every pending mapping of this ontology, including other pages, regardless of the current filter.' },
  'scopeOntology': { zh: '{name} v{version}；结论与意见会记录在审核留痕中。', en: '{name} v{version}; the decision and note will be recorded in the review trail.' },
  'title': { zh: '语义映射', en: 'Semantic mappings' },

  'ontologyLabel': { zh: '选择本体：', en: 'Ontology:' },
  'ontologyPlaceholder': { zh: '请选择本体', en: 'Select an ontology' },
  'ontologyOption': { zh: '{name} v{version}（{status}）', en: '{name} v{version} ({status})' },

  'bulkConfirm': { zh: '确认全部待审', en: 'Confirm all pending' },
  'bulkReject': { zh: '拒绝全部待审', en: 'Reject all pending' },
  // The count is in the message because paging makes the button ambiguous: it reviews every
  // *pending* mapping of the ontology, not the rows on the visible page.
  'bulkConfirmDone': { zh: '已确认 {count} 条待审核映射', en: 'Confirmed {count} pending mappings' },
  'bulkRejectDone': { zh: '已拒绝 {count} 条待审核映射', en: 'Rejected {count} pending mappings' },
  'totalRows': { zh: '共 {count} 条', en: '{count} total' },

  'colMappingType': { zh: '映射类型', en: 'Mapping type' },
  'colSourceTable': { zh: '来源表', en: 'Source table' },
  'colSourceColumn': { zh: '来源字段', en: 'Source column' },
  'colTargetObject': { zh: '目标对象', en: 'Target object' },
  'colTargetAttribute': { zh: '目标属性', en: 'Target attribute' },
  'colConfidence': { zh: '置信度', en: 'Confidence' },
  'colStatus': { zh: '状态', en: 'Status' },
  'colReviewer': { zh: '审核人', en: 'Reviewer' },

  'loadOntologiesFailed': { zh: '获取本体列表失败', en: 'Could not load the ontology list' },
  'loadMappingsFailed': { zh: '获取语义映射失败', en: 'Could not load the semantic mappings' },
  'reviewFailed': { zh: '审核失败', en: 'Review failed' },
  'retry': { zh: '重试', en: 'Retry' },
  'noOntologies': { zh: '没有可审核的本体', en: 'No ontologies to review' },
  // Mapping is the *destination* of a flow, so an empty selector here is not a state to
  // describe but a step to name. The page used to be a dead end on a fresh install: no
  // ontologies, no rows, and nothing saying where they come from.
  'noOntologiesHint': {
    zh: '映射依附于本体，本体由扫描到的表结构生成。请先到「数据接入」登记并扫描业务库，再回「本体建模」生成草案——之后待审核的映射会出现在这里。',
    en: 'Mappings hang off an ontology, and an ontology comes from a scanned schema. Register and scan the source under Data sources, generate a draft under Modelling, and the mappings to review will appear here.',
  },
  'noMappings': { zh: '该本体没有语义映射', en: 'This ontology has no semantic mappings' },
  'viewTable': { zh: '表格', en: 'Table' },
  'viewGraph': { zh: '连线', en: 'Connections' },
  'graphTitle': { zh: '物理表到业务对象的连线', en: 'Physical tables to business objects' },
  'graphHint': {
    zh: '左侧是物理表与字段，右侧是业务对象与属性。连线颜色表示审核状态；点击连线查看映射、证据与审核入口。',
    en: 'Physical tables and columns on the left, business objects and attributes on the right. Line colour is the review status; click a line to inspect the mapping, evidence and review action.',
  },
  'graphSource': { zh: '物理表', en: 'Physical tables' },
  'graphTarget': { zh: '业务对象', en: 'Business objects' },
  'graphEmpty': { zh: '当前筛选下没有可绘制的映射', en: 'No mappings to draw under the current filter' },
  'graphConfirmed': { zh: '已确认', en: 'Confirmed' },
  'graphPending': { zh: '待审核', en: 'Pending' },
  'graphRejected': { zh: '已拒绝', en: 'Rejected' },
  'graphSelected': { zh: '选中映射', en: 'Selected mapping' },
  'graphConfidence': { zh: '置信度 {value}%', en: 'Confidence {value}%' },
  'graphSourceColumnMissing': { zh: '（表级映射）', en: '(table-level mapping)' },
  'graphTargetAttributeMissing': { zh: '（对象级映射）', en: '(object-level mapping)' },
  'graphEdgeLabel': { zh: '{source} → {target}', en: '{source} → {target}' },
  'graphFilterTable': { zh: '来源表', en: 'Source table' },
  'graphFilterObject': { zh: '目标对象', en: 'Target object' },
  'graphFilterStatus': { zh: '审核状态', en: 'Review status' },
  'graphAllTables': { zh: '全部来源表', en: 'All source tables' },
  'graphAllObjects': { zh: '全部目标对象', en: 'All target objects' },
  'graphAllStatuses': { zh: '全部状态', en: 'All statuses' },
  'graphFilteredCount': { zh: '{count} 条连线', en: '{count} connections' },
  'graphFilterHint': { zh: '先选一张来源表，再逐条查看；指向同一点的多条线会按次序错开。', en: 'Choose one source table first, then read the edges one by one; edges into the same row are offset.' },
};
