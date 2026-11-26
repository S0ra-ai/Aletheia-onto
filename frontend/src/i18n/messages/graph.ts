/**
 * graph —— 页面：pages/graph/OntologyGraph.tsx
 *
 * 两种语言都在这里，页面通过 `t('graph.…')` 取用。缺一个键会让 `t()` 渲染出
 * `⟦key⟧` 而不是空白——缺口在界面上就能看见，并由 tests/test_ui_messages.py 断言。
 */
import type { MessageEntry } from './shell';

export const graph: Record<string, MessageEntry> = {
  'title': { zh: '知识图谱预览', en: 'Ontology graph preview' },
  'subtitle': { zh: '业务对象与关系的图结构，用于发现建模缺口', en: 'The graph of business objects and their relations, for spotting modelling gaps' },
  'issuesOnly': { zh: '只看有问题的对象', en: 'Only objects with problems' },
  'selectOntology': { zh: '选择本体', en: 'Select an ontology' },
  'publishedSuffix': { zh: '（已发布）', en: ' (published)' },

  'loadOntologiesFailed': { zh: '加载本体列表失败', en: 'Could not load the ontology list' },
  'loadGraphFailed': { zh: '加载知识图谱失败', en: 'Could not load the ontology graph' },
  'empty': { zh: '该本体尚无业务对象。请先接入数据源并生成本体草案。', en: 'This ontology has no business objects yet. Connect a data source and generate a draft ontology first.' },
  'ariaLabel': {
    zh: '{name} 的业务对象关系图，共 {objects} 个对象、{relations} 条关系',
    en: 'Graph of the business objects of {name}: {objects} objects and {relations} relations',
  },

  'legendNormal': { zh: '正常', en: 'Healthy' },
  'legendNoRules': { zh: '无规则（不产出判定）', en: 'No rules (producing no decisions)' },
  'legendUnbound': { zh: '未绑定来源表', en: 'Not bound to a source table' },
  'legendHint': { zh: '圆圈大小表示关联数量 · 悬停显示外键', en: 'Circle size shows the number of connections · hover a node to see its foreign key' },

  'structureTitle': { zh: '图结构', en: 'Graph structure' },
  'statObjects': { zh: '业务对象', en: 'Business objects' },
  'statRelations': { zh: '关系', en: 'Relations' },
  'statDomain': { zh: '领域', en: 'Domain' },
  'statVersion': { zh: '版本', en: 'Version' },

  'nodeCode': { zh: '编码', en: 'Code' },
  'nodeSourceTable': { zh: '来源表', en: 'Source table' },
  'nodeUnbound': { zh: '未绑定', en: 'Not bound' },
  'nodeAttributes': { zh: '属性', en: 'Attributes' },
  'nodeRules': { zh: '规则', en: 'Rules' },
  'nodeDegree': { zh: '关联', en: 'Connections' },

  'gapsTitle': { zh: '建模缺口', en: 'Modelling gaps' },
  'noGaps': { zh: '未发现孤立对象或缺失规则。', en: 'No isolated objects or missing rules.' },
  'isolatedTitle': { zh: '孤立对象（无任何关联）', en: 'Isolated objects (no connections)' },
  'noRulesTitle': { zh: '无规则对象（不产出判定）', en: 'Objects without rules (producing no decisions)' },
  // What the inference can and cannot tell from a schema. The server sends the same paragraph
  // in Chinese (`graph.notes.limitation`) for the CLI; this is static copy rather than data --
  // it describes the platform's method, not the deployment's model -- so the console keeps its
  // own wording and the server's field stops being read here.
  'limitation': {
    zh: '边的类型由外键推断：组成（子记录随主体存在）、聚合（必填但独立）、关联（可选）；中间表折叠为多对多，基数见关系编码。分类质量取决于模式质量——没有外键或非空约束的库只能得到最弱的分类，此时外键列名是判断关联含义的依据。',
    en: 'Edge kinds are inferred from foreign keys: composition (the child exists through its parent), aggregation (required but independent), association (optional); junction tables fold into many-to-many, with the cardinality in the relation code. How good that inference is depends on how good the schema is — a database with no foreign keys or NOT NULL constraints gets the weakest kind, and there the column name is what tells you what the relation means.',
  },
  'limitationTitle': { zh: '关系表达力限制', en: 'Limits of relation expressiveness' },

  // The editable workbench inside an ontology's detail page.
  'workbenchTitle': { zh: '图谱建模工作台', en: 'Graph modelling workbench' },
  'workbenchSubtitle': {
    zh: '在对象与关系之间直接选择，右侧修改声明。图谱是模型的另一视图，不是第二份存储。',
    en: 'Select objects and relations directly, then edit on the right. The graph is another view of the model, not a second store.',
  },
  'workbenchSearch': { zh: '搜索对象、编码或来源表', en: 'Search object, code or source table' },
  'workbenchSelectHint': { zh: '选择一个对象或关系，查看并修改它的声明。', en: 'Select an object or a relation to inspect and edit its declaration.' },
  'workbenchGraph': { zh: '对象关系图', en: 'Object and relation graph' },
  'workbenchAttributes': { zh: '属性', en: 'Attributes' },
  'workbenchRelations': { zh: '关系', en: 'Relations' },
  'workbenchRules': { zh: '规则', en: 'Rules' },
  'workbenchNoAttributes': { zh: '该对象还没有属性', en: 'This object has no attributes yet' },
  'workbenchNoRelations': { zh: '该对象还没有关系', en: 'This object has no relations yet' },
  'workbenchSelectObject': { zh: '选中对象', en: 'Selected object' },
  'workbenchSelectRelation': { zh: '选中关系', en: 'Selected relation' },
  'workbenchAddObject': { zh: '新建对象', en: 'New object' },
  'workbenchAddAttribute': { zh: '新增属性', en: 'Add attribute' },
  'workbenchAddRelation': { zh: '新增关系', en: 'Add relation' },
  'workbenchEditObject': { zh: '编辑对象', en: 'Edit object' },
  'workbenchOpenObject': { zh: '打开对象详情', en: 'Open object detail' },
  'workbenchEditRelation': { zh: '编辑关系', en: 'Edit relation' },
  'workbenchEmpty': { zh: '这个本体还没有对象，先新建一个再开始连线。', en: 'This ontology has no objects yet. Create one to start connecting.' },
  'workbenchNoMatch': { zh: '没有匹配的对象', en: 'No matching object' },
  'workbenchReadOnly': { zh: '当前版本不可编辑；图谱仍可用于阅读模型结构。', en: 'This version is not editable; the graph is still available for reading the model.' },
  'workbenchSelfLoop': { zh: '自关联', en: 'Self relation' },
  'workbenchForeignKey': { zh: '外键：{key}', en: 'Foreign key: {key}' },
  'workbenchCardinality': { zh: '基数：{value}', en: 'Cardinality: {value}' },
  'workbenchRelationKind': { zh: '关系类型：{value}', en: 'Relation kind: {value}' },
  'workbenchOptional': { zh: '可选关系', en: 'Optional relation' },
  'workbenchRequired': { zh: '必填关系', en: 'Required relation' },
  'workbenchDegree': { zh: '{count} 条关联', en: '{count} connections' },
  'workbenchSource': { zh: '来源：{table}', en: 'Source: {table}' },
  'workbenchIssuesOnly': { zh: '只看建模缺口', en: 'Only modelling gaps' },
  'workbenchIssues': { zh: '建模缺口', en: 'Modelling gaps' },
  'workbenchNoIssues': { zh: '没有发现未绑定来源或孤立对象。', en: 'No unbound sources or isolated objects found.' },
};
