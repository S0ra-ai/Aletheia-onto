/**
 * The shell: navigation, header, loading, and the language switch itself.
 *
 * Each screen adds its own file next to this one and exports the same shape. `MESSAGES` in
 * `./index.ts` merges them, and a test asserts that every key exists in both languages and
 * that the placeholder names match -- a translation is a claim about the other language, and
 * the only part of it a machine can check is the shape.
 */

export interface MessageEntry {
  zh: string;
  en: string;
}

export const shell = {
  'app.name': { zh: '本体改造研发平台', en: 'Aletheia Ontology Platform' },
  // The sidebar's wordmark, which is not the same string as the title: the sider is 200px and
  // the full English name does not fit it -- it rendered as 「Aletheia Ontology P」, cut
  // mid-word with no ellipsis, on every English screen.
  'app.siderName': { zh: '本体改造研发平台', en: 'Aletheia' },
  // The sidebar's collapsed form. 「本体」 is one glyph wide in Chinese; the English one is the
  // product's name, because "Onto" is not a word.
  'app.nameShort': { zh: '本体', en: 'Aletheia' },
  'app.loading': { zh: '加载中…', en: 'Loading…' },

  'nav.workbench': { zh: '工作台', en: 'Workbench' },
  'nav.datasource': { zh: '数据接入', en: 'Data sources' },
  'nav.ontology': { zh: '知识建模', en: 'Modelling' },
  'nav.governance': { zh: '治理与留痕', en: 'Governance' },
  'nav.chat': { zh: '业务研判', en: 'Ask the model' },
  'nav.analytics': { zh: '智能问数', en: 'Analytics' },
  'nav.more': { zh: '更多工具', en: 'More tools' },
  'nav.objects': { zh: '对象浏览', en: 'Business objects' },
  'nav.graph': { zh: '本体图谱', en: 'Ontology graph' },
  // Short on purpose: the sider is 200px, and 「Knowledge base」 rendered as 「Knowledge ba…」.
  'nav.knowledge': { zh: '文档知识库', en: 'Knowledge' },
  'nav.mapping': { zh: '语义映射', en: 'Mappings' },
  'nav.rules': { zh: '业务规则', en: 'Business rules' },
  'nav.feedback': { zh: '反馈闭环', en: 'Feedback' },
  'nav.workflow': { zh: '工作流管理', en: 'Workflows' },
  'nav.permission': { zh: '权限管理', en: 'Permissions' },
  'nav.tenancy': { zh: '租户管理', en: 'Tenants' },
  'nav.backup': { zh: '数据备份', en: 'Backups' },
  'nav.model': { zh: '模型配置', en: 'Model' },
  'nav.demo': { zh: '演示中心', en: 'Demo' },

  'role.admin': { zh: '系统管理员', en: 'Administrator' },
  'role.ontology_engineer': { zh: '本体工程师', en: 'Ontology engineer' },
  'role.business_expert': { zh: '业务专家', en: 'Business expert' },
  'role.operator': { zh: '操作员', en: 'Operator' },
  'role.analyst': { zh: '分析师', en: 'Analyst' },
  'role.ai_agent': { zh: 'AI 智能体', en: 'AI agent' },

  'account.logout': { zh: '退出登录', en: 'Sign out' },
  'account.language': { zh: '语言', en: 'Language' },
  'account.chinese': { zh: '中文', en: '中文' },
  'account.english': { zh: 'English', en: 'English' },

  'login.title': { zh: '本体改造研发平台', en: 'Aletheia Ontology Platform' },
  'login.subtitle': { zh: '请使用平台账号登录。', en: 'Sign in with a platform account.' },
  'login.username': { zh: '用户名', en: 'Username' },
  'login.password': { zh: '密码', en: 'Password' },
  'login.usernameRequired': { zh: '请输入用户名', en: 'Enter a username' },
  'login.passwordRequired': { zh: '请输入密码', en: 'Enter a password' },
  'login.submit': { zh: '登录', en: 'Sign in' },
  'login.failed': { zh: '登录失败，请重试。', en: 'Sign-in failed. Try again.' },
  // Shown while the stored session is being checked, which is the first thing every
  // signed-in visitor sees on every refresh. It was a Chinese literal on the component, so
  // in English mode the loading state of the whole application was the one screen that
  // stayed in the other language.
  'login.verifying': { zh: '正在校验登录状态', en: 'Checking your session…' },
  'login.firstRun': {
    zh: '首次使用：管理员账号是 admin，口令在 aletheia init 的输出里，只显示一次。忘记了就在服务器上运行 aletheia passwd 重设（会提示输入新口令）。',
    en: 'First run: the administrator account is admin, and its password is printed once by aletheia init. If it is lost, run aletheia passwd on the server to set a new one (it prompts, so the password stays out of your shell history).',
  },

  'notFound.title': { zh: '页面不存在', en: 'Page not found' },
  'notFound.subtitle': {
    zh: '这个地址没有对应的页面。可能是链接已失效，或地址被手写时有出入。',
    en: 'Nothing is served at this address. The link may be stale, or the address may have been typed from memory.',
  },
  'notFound.back': { zh: '返回工作台', en: 'Back to the workbench' },

  // The error boundary's copy lives in `errors.ts` with the component it belongs to. These four
  // were scaffolded here first and became byte-identical duplicates -- a second place for the
  // same sentence to drift, which is the shape this whole file exists to avoid.

  'common.refresh': { zh: '刷新', en: 'Refresh' },
  'common.confirm': { zh: '确认', en: 'Confirm' },
  'common.cancel': { zh: '取消', en: 'Cancel' },
  'common.actions': { zh: '操作', en: 'Actions' },
  // Punctuation is part of the language, so the separator is a message like any other.
  'common.listSeparator': { zh: '、', en: ', ' },
  'common.empty': { zh: '暂无数据', en: 'No data' },
  'common.loadFailed': { zh: '加载失败', en: 'Could not load' },
} as const;
