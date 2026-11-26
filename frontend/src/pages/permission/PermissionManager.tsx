import React, { useCallback, useContext, useEffect, useState } from 'react';
import {
  API_KEY_STATUS,
  CAPABILITY,
  TOOL_REVIEW_STATUS,
  TOOL_RISK,
  TOOL_STATUS,
  TOOL_TYPE,
  USER_STATUS,
} from '../../i18n/labels';
import { useLabel, useT } from '../../i18n/locale';
import { Alert, Badge, Button, Card, Form, Input, Modal, Popconfirm, Select, Space, Switch, Table, Tabs, Tag, Tooltip, Typography, message } from 'antd';
import { PlusOutlined, CheckCircleOutlined, CloseCircleOutlined, KeyOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { authApi, permissionApi, requestErrorMessage, ssoApi, toolApi } from '../../api';
import { AuthContext } from '../../auth/context';
import GuidedEmpty from '../../components/GuidedEmpty';
import { useTabParam } from '../../hooks/useTabParam';
import type {
  PermissionRole,
  PermissionPolicy,
  SsoGroupMapping,
  SsoStatus,
  ToolDefinition,
  ToolExecutionLog,
  ApiKey,
  ApiKeyCreated,
  UserAccount,
} from '../../types';

const PermissionManager: React.FC = () => {
  const label = useLabel();
  const auth = useContext(AuthContext);
  const [tab, setTab] = useTabParam('roles');
  const navigate = useNavigate();
  const [roles, setRoles] = useState<PermissionRole[]>([]);
  const [policies, setPolicies] = useState<PermissionPolicy[]>([]);
  const [tools, setTools] = useState<ToolDefinition[]>([]);
  const [pendingReviews, setPendingReviews] = useState<ToolExecutionLog[]>([]);
  const [apiKeys, setApiKeys] = useState<ApiKey[]>([]);
  const [users, setUsers] = useState<UserAccount[]>([]);
  const [userRoles, setUserRoles] = useState<string[]>([]);
  const [apiKeyRoles, setApiKeyRoles] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  // SSO lives on this page because a group mapping *is* a role assignment: it is where a
  // provider group becomes a platform capability. It had no screen at all, so an SSO
  // deployment had to declare it with curl -- and until one mapping existed every SSO login
  // was refused, by design, with nothing in the product to resolve it.
  const [sso, setSso] = useState<SsoStatus | null>(null);
  const [ssoMappings, setSsoMappings] = useState<SsoGroupMapping[]>([]);
  const [ssoModalOpen, setSsoModalOpen] = useState(false);
  const [ssoForm] = Form.useForm();
  const [roleModalOpen, setRoleModalOpen] = useState(false);
  const [policyModalOpen, setPolicyModalOpen] = useState(false);
  const [apiKeyModalOpen, setApiKeyModalOpen] = useState(false);
  const [userModalOpen, setUserModalOpen] = useState(false);
  const [editingRole, setEditingRole] = useState<PermissionRole | null>(null);
  const [passwordUser, setPasswordUser] = useState<UserAccount | null>(null);
  const [roleUser, setRoleUser] = useState<UserAccount | null>(null);
  const [createdApiKey, setCreatedApiKey] = useState<ApiKeyCreated | null>(null);
  const [roleForm] = Form.useForm();
  const [policyForm] = Form.useForm();
  const [apiKeyForm] = Form.useForm();
  const [userForm] = Form.useForm();
  const [passwordForm] = Form.useForm();
  const [userRoleForm] = Form.useForm();
  const t = useT();

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [r, p, t, pr, ssoStatus, keys, accounts] = await Promise.all([
        permissionApi.getRoles(),
        permissionApi.getPolicies(),
        toolApi.list(),
        toolApi.getPendingReviews(),
        ssoApi.status().catch(() => null),
        authApi.listApiKeys(),
        authApi.listUsers(),
      ]);
      setRoles(r);
      setPolicies(p);
      setTools(t);
      setPendingReviews(pr);
      setSso(ssoStatus);
      setSsoMappings(ssoStatus?.mappings ?? []);
      setApiKeys(keys.items);
      setApiKeyRoles(keys.roles);
      setUsers(accounts.items);
      setUserRoles(accounts.roles);
    } catch (error) {
      // A failure here left roles, policies, tools and pending reviews all empty with
      // nothing shown -- the whole page rendered as "there is nothing configured".
      message.error(requestErrorMessage(error, t('permission.loadFailed')));
    }
    setLoading(false);
  }, [t]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const openRoleModal = (role: PermissionRole | null = null) => {
    setEditingRole(role);
    roleForm.resetFields();
    roleForm.setFieldsValue(role
      ? { ...role, capabilities: role.capabilities }
      : { capabilities: ['platform:read'] });
    setRoleModalOpen(true);
  };

  const handleSaveRole = async (values: {
    code: string;
    name: string;
    description?: string;
    isSystem?: boolean;
    capabilities: string[];
  }) => {
    try {
      if (editingRole) {
        await permissionApi.updateRole(editingRole.id, {
          name: values.name,
          description: values.description,
          capabilities: values.capabilities,
        });
        message.success(t('permission.roleUpdated'));
      } else {
        await permissionApi.createRole(values);
        message.success(t('permission.roleCreated'));
      }
      setRoleModalOpen(false);
      setEditingRole(null);
      roleForm.resetFields();
      void loadAll();
    } catch (e: any) {
      message.error(requestErrorMessage(e, t(editingRole ? 'permission.updateFailed' : 'permission.createFailed')));
    }
  };

  const handleUpsertPolicy = async (values: any) => {
    try {
      await permissionApi.upsertPolicy({
        roleId: values.roleId,
        objectCode: values.objectCode,
        canRead: values.canRead ?? true,
        canWrite: values.canWrite ?? false,
        canExecute: values.canExecute ?? false,
        canDelete: values.canDelete ?? false,
        description: values.description || '',
      });
      message.success(t('permission.policySaved'));
      setPolicyModalOpen(false);
      policyForm.resetFields();
      loadAll();
    } catch (e: any) {
      message.error(requestErrorMessage(e, t('permission.saveFailed')));
    }
  };

  const handleDeleteRole = async (role: PermissionRole) => {
    try {
      await permissionApi.deleteRole(role.id);
      message.success(t('permission.roleDeleted', { name: role.name }));
      void loadAll();
    } catch (error) {
      message.error(requestErrorMessage(error, t('permission.roleDeleteFailed')));
    }
  };

  const handleReview = async (logId: number, decision: string) => {
    try {
      await toolApi.reviewExecution(logId, { decision });
      message.success(decision === 'approved' ? t('permission.reviewApproved') : t('permission.reviewRejected'));
      loadAll();
    } catch (error) {
      message.error(requestErrorMessage(error, t('permission.reviewFailed')));
    }
  };

  const handleCreateApiKey = async (values: { name: string; roleCode: string; expiresDays: number }) => {
    try {
      const created = await authApi.createApiKey(values);
      setCreatedApiKey(created);
      setApiKeyModalOpen(false);
      apiKeyForm.resetFields();
      message.success(t('permission.apiKeyCreated'));
      void loadAll();
    } catch (error) {
      message.error(requestErrorMessage(error, t('permission.apiKeyCreateFailed')));
    }
  };

  const handleRevokeApiKey = async (key: ApiKey) => {
    try {
      await authApi.revokeApiKey(key.id);
      message.success(t('permission.apiKeyRevoked', { name: key.name }));
      void loadAll();
    } catch (error) {
      message.error(requestErrorMessage(error, t('permission.apiKeyRevokeFailed')));
    }
  };

  const handleCreateUser = async (values: {
    username: string; password: string; roleCode: string; displayName?: string;
  }) => {
    try {
      await authApi.createUser(values);
      message.success(t('permission.userCreated', { username: values.username }));
      setUserModalOpen(false);
      userForm.resetFields();
      void loadAll();
    } catch (error) {
      message.error(requestErrorMessage(error, t('permission.userCreateFailed')));
    }
  };

  const handleUserStatus = async (user: UserAccount) => {
    const status = user.status === 'active' ? 'disabled' : 'active';
    try {
      await authApi.setUserStatus(user.username, status);
      message.success(t(status === 'active' ? 'permission.userEnabled' : 'permission.userDisabled', {
        username: user.username,
      }));
      void loadAll();
    } catch (error) {
      message.error(requestErrorMessage(error, t('permission.userStatusFailed')));
    }
  };

  const handleDeleteUser = async (user: UserAccount) => {
    try {
      const result = await authApi.deleteUser(user.username);
      message.success(t('permission.userDeleted', {
        username: user.username,
        count: result.revokedSessions,
      }));
      void loadAll();
    } catch (error) {
      message.error(requestErrorMessage(error, t('permission.userDeleteFailed')));
    }
  };

  const handleResetPassword = async (values: { newPassword: string }) => {
    if (!passwordUser) return;
    try {
      await authApi.resetUserPassword(passwordUser.username, values);
      message.success(t('permission.passwordReset', { username: passwordUser.username }));
      setPasswordUser(null);
      passwordForm.resetFields();
    } catch (error) {
      message.error(requestErrorMessage(error, t('permission.passwordResetFailed')));
    }
  };

  const openUserRoleModal = (user: UserAccount) => {
    setRoleUser(user);
    userRoleForm.setFieldsValue({ roleCode: user.roleCode });
  };

  const handleChangeUserRole = async (values: { roleCode: string }) => {
    if (!roleUser) return;
    try {
      await authApi.changeUserRole(roleUser.username, values.roleCode);
      message.success(t('permission.userRoleChanged', {
        username: roleUser.username,
        role: values.roleCode,
      }));
      setRoleUser(null);
      userRoleForm.resetFields();
      void loadAll();
    } catch (error) {
      message.error(requestErrorMessage(error, t('permission.userRoleChangeFailed')));
    }
  };

  const roleColumns = [
    { title: t('permission.code'), dataIndex: 'code', key: 'code', render: (v: string) => <Tag>{v}</Tag> },
    { title: t('permission.name'), dataIndex: 'name', key: 'name' },
    { title: t('permission.description'), dataIndex: 'description', key: 'description' },
    {
      title: t('permission.capabilities'),
      dataIndex: 'capabilities',
      key: 'capabilities',
      render: (values: string[]) => values.map((value) => (
        <Tag color="cyan" key={value}>{label(CAPABILITY, value)}</Tag>
      )),
    },
    { title: t('permission.systemRole'), dataIndex: 'isSystem', key: 'isSystem', render: (v: number) => v ? <Tag color="blue">{t('permission.yes')}</Tag> : '-' },
    {
      title: t('permission.roleUsage'),
      key: 'usage',
      render: (_: unknown, row: PermissionRole) => (
        <Space size={4} wrap>
          <Tag>{t('permission.usageUsers', { count: row.userCount })}</Tag>
          <Tag>{t('permission.usageApiKeys', { count: row.apiKeyCount })}</Tag>
          <Tag>{t('permission.usageSso', { count: row.ssoMappingCount })}</Tag>
        </Space>
      ),
    },
    {
      title: t('permission.actions'),
      key: 'actions',
      render: (_: unknown, row: PermissionRole) => (
        !row.editable
          ? <Typography.Text type="secondary">{t('permission.builtinRoleReadOnly')}</Typography.Text>
          : <Space>
            <Button type="link" onClick={() => openRoleModal(row)}>{t('permission.editRole')}</Button>
            <Tooltip title={row.userCount + row.apiKeyCount + row.ssoMappingCount > 0
              ? t('permission.roleDeleteInUse')
              : ''}
            >
              <Button
                type="link"
                danger
                disabled={row.userCount + row.apiKeyCount + row.ssoMappingCount > 0}
                onClick={() => Modal.confirm({
                  title: t('permission.roleDeleteConfirm', { name: row.name }),
                  content: t('permission.roleDeleteDetail', {
                    policies: row.policyCount,
                    tools: row.toolAuthorizationCount,
                  }),
                  okText: t('permission.delete'),
                  okButtonProps: { danger: true },
                  cancelText: t('permission.cancel'),
                  onOk: () => handleDeleteRole(row),
                })}
              >
                {t('permission.deleteRole')}
              </Button>
            </Tooltip>
          </Space>
      ),
    },
  ];

  const userColumns = [
    { title: t('permission.username'), dataIndex: 'username', key: 'username' },
    { title: t('permission.displayName'), dataIndex: 'displayName', key: 'displayName' },
    { title: t('permission.role'), dataIndex: 'roleCode', key: 'roleCode', render: (value: string) => <Tag color="blue">{value}</Tag> },
    {
      title: t('permission.status'), dataIndex: 'status', key: 'status',
      render: (value: string) => <Tag color={value === 'active' ? 'green' : 'default'}>{label(USER_STATUS, value)}</Tag>,
    },
    { title: t('permission.createdAt'), dataIndex: 'createdAt', key: 'createdAt', render: (value: string | null) => value || '-' },
    { title: t('permission.lastLoginAt'), dataIndex: 'lastLoginAt', key: 'lastLoginAt', render: (value: string | null) => value || t('permission.neverSignedIn') },
    {
      title: t('permission.actions'), key: 'actions', width: 380,
      render: (_: unknown, row: UserAccount) => <Space>
        <Button type="link" onClick={() => openUserRoleModal(row)}>
          {t('permission.changeRole')}
        </Button>
        <Button type="link" onClick={() => { setPasswordUser(row); passwordForm.resetFields(); }}>
          {t('permission.resetPassword')}
        </Button>
        {row.username !== auth?.user?.username && <Popconfirm
          title={t(row.status === 'active' ? 'permission.disableUserConfirm' : 'permission.enableUserConfirm', {
            username: row.username,
          })}
          onConfirm={() => void handleUserStatus(row)}
        >
          <Button type="link" danger={row.status === 'active'}>
            {t(row.status === 'active' ? 'permission.disableUser' : 'permission.enableUser')}
          </Button>
        </Popconfirm>}
        {row.username !== auth?.user?.username && <Popconfirm
          title={t('permission.deleteUserConfirm', { username: row.username })}
          description={t('permission.deleteUserDetail')}
          okText={t('permission.delete')}
          okButtonProps={{ danger: true }}
          onConfirm={() => void handleDeleteUser(row)}
        >
          <Button type="link" danger>{t('permission.deleteUser')}</Button>
        </Popconfirm>}
      </Space>,
    },
  ];

  const policyColumns = [
    { title: t('permission.role'), dataIndex: 'roleName', key: 'roleName', render: (_: string, r: PermissionPolicy) => <Tag>{r.roleCode || r.roleId}</Tag> },
    { title: t('permission.object'), dataIndex: 'objectCode', key: 'objectCode', render: (v: string) => <Tag color="purple">{v}</Tag> },
    {
      title: t('permission.read'), dataIndex: 'canRead', key: 'canRead',
      render: (v: number) => v ? <CheckCircleOutlined style={{ color: '#52c41a' }} /> : <CloseCircleOutlined style={{ color: '#ccc' }} />,
    },
    {
      title: t('permission.write'), dataIndex: 'canWrite', key: 'canWrite',
      render: (v: number) => v ? <CheckCircleOutlined style={{ color: '#52c41a' }} /> : <CloseCircleOutlined style={{ color: '#ccc' }} />,
    },
    {
      title: t('permission.execute'), dataIndex: 'canExecute', key: 'canExecute',
      render: (v: number) => v ? <CheckCircleOutlined style={{ color: '#52c41a' }} /> : <CloseCircleOutlined style={{ color: '#ccc' }} />,
    },
    {
      title: t('permission.delete'), dataIndex: 'canDelete', key: 'canDelete',
      render: (v: number) => v ? <CheckCircleOutlined style={{ color: '#52c41a' }} /> : <CloseCircleOutlined style={{ color: '#ccc' }} />,
    },
    { title: t('permission.description'), dataIndex: 'description', key: 'description' },
  ];

  const toolColumns = [
    { title: t('permission.code'), dataIndex: 'code', key: 'code', render: (v: string) => <Tag>{v}</Tag> },
    { title: t('permission.name'), dataIndex: 'name', key: 'name' },
    { title: t('permission.type'), dataIndex: 'toolType', key: 'toolType', render: (v: string) => <Tag color={v === 'mutation' ? 'red' : 'blue'}>{label(TOOL_TYPE, v)}</Tag> },
    { title: t('permission.riskLevel'), dataIndex: 'riskLevel', key: 'riskLevel', render: (v: string) => {
      const color = v === 'high' ? 'red' : v === 'medium' ? 'orange' : 'green';
      return <Tag color={color}>{label(TOOL_RISK, v)}</Tag>;
    }},
    { title: t('permission.requiresReview'), dataIndex: 'requiresReview', key: 'requiresReview', render: (v: number) => v ? <Tag color="warning">{t('permission.yes')}</Tag> : '-' },
    { title: t('permission.status'), dataIndex: 'status', key: 'status', render: (v: string) => label(TOOL_STATUS, v) },
  ];

  const reviewColumns = [
    { title: 'ID', dataIndex: 'id', key: 'id', width: 60 },
    { title: t('permission.tool'), dataIndex: 'toolCode', key: 'toolCode', render: (v: string) => <Tag>{v}</Tag> },
    { title: t('permission.role'), dataIndex: 'agentRole', key: 'agentRole' },
    { title: t('permission.object'), dataIndex: 'objectCode', key: 'objectCode' },
    { title: t('permission.instance'), dataIndex: 'instanceId', key: 'instanceId' },
    { title: t('permission.status'), dataIndex: 'status', key: 'status', render: (v: string) => <Tag color={v === 'approved' ? 'green' : v === 'rejected' ? 'red' : 'orange'}>{label(TOOL_REVIEW_STATUS, v)}</Tag> },
    { title: t('permission.duration'), dataIndex: 'durationMs', key: 'durationMs', render: (v: number) => `${v}ms` },
    { title: t('permission.createdAt'), dataIndex: 'createdAt', key: 'createdAt' },
    {
      title: t('permission.actions'), key: 'action', width: 160,
      render: (_: any, record: ToolExecutionLog) => (
        <Space>
          <Button size="small" type="primary" onClick={() => handleReview(record.id, 'approved')}>{t('permission.approve')}</Button>
          <Popconfirm title={t('permission.confirmReject')} onConfirm={() => handleReview(record.id, 'rejected')}>
            <Button size="small" danger>{t('permission.reject')}</Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const apiKeyColumns = [
    { title: t('permission.name'), dataIndex: 'name', key: 'name' },
    { title: t('permission.keyPrefix'), dataIndex: 'keyPrefix', key: 'keyPrefix', render: (value: string) => <Typography.Text code>{value}…</Typography.Text> },
    { title: t('permission.role'), dataIndex: 'roleCode', key: 'roleCode', render: (value: string) => <Tag color="blue">{value}</Tag> },
    {
      title: t('permission.status'), dataIndex: 'status', key: 'status',
      render: (value: string) => <Tag color={value === 'active' ? 'green' : value === 'expired' ? 'orange' : 'default'}>
        {label(API_KEY_STATUS, value)}
      </Tag>,
    },
    { title: t('permission.createdBy'), dataIndex: 'createdBy', key: 'createdBy' },
    { title: t('permission.createdAt'), dataIndex: 'createdAt', key: 'createdAt' },
    { title: t('permission.expiresAt'), dataIndex: 'expiresAt', key: 'expiresAt' },
    { title: t('permission.lastUsedAt'), dataIndex: 'lastUsedAt', key: 'lastUsedAt', render: (value: string | null) => value || t('permission.neverUsed') },
    {
      title: t('permission.actions'), key: 'actions', width: 110,
      render: (_: unknown, row: ApiKey) => row.status !== 'revoked'
        ? <Popconfirm title={t('permission.revokeApiKeyConfirm', { name: row.name })} onConfirm={() => void handleRevokeApiKey(row)}>
          <Button type="link" danger>{t('permission.revokeApiKey')}</Button>
        </Popconfirm>
        : '-',
    },
  ];

  const handleDeclareSso = async (values: { providerGroup: string; roleCode: string; note?: string }) => {
    try {
      await ssoApi.declare(values.providerGroup.trim(), values.roleCode, values.note || '');
      message.success(t('permission.mappingDeclared'));
      setSsoModalOpen(false);
      ssoForm.resetFields();
      await loadAll();
    } catch (error) {
      // The server rejects an unknown role by name; discarding that would leave the admin
      // guessing which role codes exist.
      message.error(requestErrorMessage(error, t('permission.declareFailed')));
    }
  };

  const handleRemoveSso = async (providerGroup: string) => {
    try {
      await ssoApi.remove(providerGroup);
      message.success(t('permission.mappingRemoved'));
      await loadAll();
    } catch (error) {
      message.error(requestErrorMessage(error, t('permission.removeFailed')));
    }
  };

  return (
    <div>
      <Tabs activeKey={tab} onChange={setTab} items={[
        {
          key: 'users',
          label: t('permission.usersTab'),
          children: (
            <Card
              title={t('permission.usersCard')}
              extra={<Button type="primary" icon={<PlusOutlined />} onClick={() => setUserModalOpen(true)}>
                {t('permission.newUser')}
              </Button>}
            >
              <Table
                dataSource={users}
                columns={userColumns}
                rowKey="username"
                loading={loading}
                pagination={false}
                size="small"
              />
            </Card>
          ),
        },
        {
          key: 'roles',
          label: t('permission.rolesTab'),
          children: (
            <Card title={t('permission.roleList')} extra={<Button icon={<PlusOutlined />} onClick={() => openRoleModal()}>{t('permission.newRole')}</Button>}>
              {!loading && roles.length === 0 ? (
                <GuidedEmpty
                  title={t('permission.noRolesTitle')}
                  body={t('permission.noRolesBody')}
                  hint={t('permission.noRolesHint')}
                >
                  <Button type="primary" icon={<PlusOutlined />} onClick={() => openRoleModal()}>
                    {t('permission.newRole')}
                  </Button>
                </GuidedEmpty>
              ) : (
                <Table dataSource={roles} columns={roleColumns} rowKey="id" loading={loading} pagination={false} size="small" />
              )}
            </Card>
          ),
        },
        {
          key: 'policies',
          label: t('permission.policiesTab'),
          children: (
            <Card title={t('permission.policiesTab')} extra={<Button icon={<PlusOutlined />} onClick={() => setPolicyModalOpen(true)}>{t('permission.newPolicy')}</Button>}>
              {!loading && policies.length === 0 ? (
                <GuidedEmpty
                  title={t('permission.noPoliciesTitle')}
                  body={t('permission.noPoliciesBody')}
                  hint={t('permission.noPoliciesHint')}
                >
                  <Button type="primary" icon={<PlusOutlined />} onClick={() => setPolicyModalOpen(true)}>
                    {t('permission.newPolicy')}
                  </Button>
                  <Button onClick={() => navigate('/ontology')}>{t('permission.goToOntology')}</Button>
                </GuidedEmpty>
              ) : (
                <Table dataSource={policies} columns={policyColumns} rowKey="id" loading={loading} pagination={false} size="small" />
              )}
            </Card>
          ),
        },
        {
          key: 'tools',
          label: t('permission.toolsTab'),
          children: (
            <Card title={t('permission.registeredTools')}>
              {!loading && tools.length === 0 ? (
                <GuidedEmpty
                  title={t('permission.noToolsTitle')}
                  body={t('permission.noToolsBody')}
                  hint={t('permission.noToolsHint')}
                >
                  <Button onClick={() => navigate('/datasource')}>{t('permission.goToDataSources')}</Button>
                </GuidedEmpty>
              ) : (
                <Table dataSource={tools} columns={toolColumns} rowKey="id" loading={loading} pagination={false} size="small" />
              )}
            </Card>
          ),
        },
        {
          key: 'sso',
          label: t('permission.ssoTab'),
          children: (
            <Card
              title={t('permission.ssoCard')}
              extra={
                <Button icon={<PlusOutlined />} onClick={() => setSsoModalOpen(true)} disabled={!sso?.enabled}>
                  {t('permission.declareMapping')}
                </Button>
              }
            >
              {sso === null ? (
                // Unknown is not "enabled". Falling through to the panel below would state
                // that SSO is on with empty fields whenever the status request failed --
                // the most misleading possible rendering of "we could not ask".
                <Alert
                  type="warning"
                  showIcon
                  title={t('permission.ssoUnknownTitle')}
                  description={t('permission.ssoUnknownDesc')}
                />
              ) : !sso.enabled ? (
                <Alert
                  type="info"
                  showIcon
                  title={t('permission.ssoDisabledTitle')}
                  description={t('permission.ssoDisabledDesc')}
                />
              ) : (
                <>
                  <Alert
                    type="success"
                    showIcon
                    style={{ marginBottom: 16 }}
                    title={t('permission.ssoEnabledTitle', { count: sso?.mappedGroups ?? 0 })}
                    description={
                      <>
                        <div>{t('permission.ssoIssuerLine', { issuer: sso?.issuer ?? '', audience: sso?.audience ?? '', algorithm: sso?.algorithm ?? '' })}</div>
                        <div>{t('permission.ssoClaimsLine', { group: sso?.groupClaim ?? '', username: sso?.usernameClaim ?? '' })}</div>
                        <div>{sso?.note}</div>
                      </>
                    }
                  />
                  {ssoMappings.length === 0 && (
                    <Alert
                      type="warning"
                      showIcon
                      style={{ marginBottom: 16 }}
                      title={t('permission.noMappingsTitle')}
                      description={t('permission.noMappingsDesc')}
                    />
                  )}
                  <Table
                    dataSource={ssoMappings}
                    rowKey="providerGroup"
                    loading={loading}
                    pagination={false}
                    size="small"
                    columns={[
                      { title: t('permission.providerGroup'), dataIndex: 'providerGroup', key: 'providerGroup' },
                      { title: t('permission.platformRole'), dataIndex: 'roleCode', key: 'roleCode', render: (role: string) => <Tag color="blue">{role}</Tag> },
                      { title: t('permission.note'), dataIndex: 'note', key: 'note' },
                      {
                        title: t('permission.actions'),
                        key: 'actions',
                        width: 100,
                        render: (_: unknown, row: SsoGroupMapping) => (
                          <Popconfirm title={t('permission.confirmRemoveMapping')} onConfirm={() => handleRemoveSso(row.providerGroup)}>
                            <Button type="link" danger>
                              {t('permission.remove')}
                            </Button>
                          </Popconfirm>
                        ),
                      },
                    ]}
                  />
                </>
              )}
            </Card>
          ),
        },
        {
          key: 'apiKeys',
          label: t('permission.apiKeysTab'),
          children: (
            <Card
              title={t('permission.apiKeysCard')}
              extra={<Button type="primary" icon={<KeyOutlined />} onClick={() => setApiKeyModalOpen(true)}>
                {t('permission.newApiKey')}
              </Button>}
            >
              <Alert
                type="info"
                showIcon
                style={{ marginBottom: 16 }}
                title={t('permission.apiKeysHintTitle')}
                description={t('permission.apiKeysHint')}
              />
              <Table
                dataSource={apiKeys}
                columns={apiKeyColumns}
                rowKey="id"
                loading={loading}
                pagination={false}
                size="small"
                locale={{ emptyText: t('permission.noApiKeys') }}
              />
            </Card>
          ),
        },
        {
          key: 'reviews',
          label: <Badge count={pendingReviews.length} size="small">{t('permission.pendingReviews')}</Badge>,
          children: (
            <Card title={t('permission.pendingExecutions')}>
              <Table dataSource={pendingReviews} columns={reviewColumns} rowKey="id" loading={loading} pagination={false} size="small" />
            </Card>
          ),
        },
      ]} />

      <Modal
        title={t('permission.declareMapping')}
        open={ssoModalOpen}
        onCancel={() => setSsoModalOpen(false)}
        onOk={() => ssoForm.submit()}
        width={480}
        destroyOnHidden
      >
        <Form form={ssoForm} name="permission-sso" layout="vertical" onFinish={handleDeclareSso}>
          <Form.Item
            name="providerGroup"
            label={t('permission.providerGroup')}
            rules={[{ required: true, message: t('permission.providerGroupRequired') }]}
            extra={t('permission.providerGroupHint')}
          >
            <Input placeholder={t('permission.providerGroupExample')} autoFocus />
          </Form.Item>
          <Form.Item name="roleCode" label={t('permission.platformRole')} rules={[{ required: true, message: t('permission.roleRequired') }]}>
            <Select options={roles.map((role) => ({ value: role.code, label: t('permission.roleOption', { name: role.name, code: role.code }) }))} />
          </Form.Item>
          <Form.Item name="note" label={t('permission.note')}>
            <Input.TextArea rows={2} placeholder={t('permission.notePlaceholder')} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={t(editingRole ? 'permission.editRoleTitle' : 'permission.newRole')}
        open={roleModalOpen}
        forceRender
        onCancel={() => { setRoleModalOpen(false); setEditingRole(null); roleForm.resetFields(); }}
        onOk={() => roleForm.submit()}
        width={450}
      >
        <Form form={roleForm} name="permission-role" layout="vertical" onFinish={handleSaveRole}>
          <Form.Item name="code" label={t('permission.roleCode')} rules={[{ required: true }]}>
            <Input placeholder={t('permission.roleCodeExample')} disabled={editingRole != null} />
          </Form.Item>
          <Form.Item name="name" label={t('permission.roleName')} rules={[{ required: true }]}>
            <Input placeholder={t('permission.roleNameExample')} />
          </Form.Item>
          <Form.Item name="description" label={t('permission.description')}>
            <Input.TextArea placeholder={t('permission.optional')} />
          </Form.Item>
          <Form.Item
            name="capabilities"
            label={t('permission.capabilities')}
            initialValue={['platform:read']}
            rules={[{ required: true, message: t('permission.capabilityRequired') }]}
          >
            <Select
              mode="multiple"
              options={Object.keys(CAPABILITY).map((value) => ({ value, label: label(CAPABILITY, value) }))}
            />
          </Form.Item>
          <Form.Item name="isSystem" label={t('permission.systemRole')} valuePropName="checked">
            <Switch disabled={editingRole != null} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal title={t('permission.newPolicyTitle')} open={policyModalOpen} onCancel={() => setPolicyModalOpen(false)} onOk={() => policyForm.submit()} width={500}>
        <Form form={policyForm} name="permission-policy" layout="vertical" onFinish={handleUpsertPolicy}>
          <Form.Item name="roleId" label={t('permission.role')} rules={[{ required: true }]}>
            <Select placeholder={t('permission.selectRole')}>
              {roles.map(r => <Select.Option key={r.id} value={r.id}>{r.name} ({r.code})</Select.Option>)}
            </Select>
          </Form.Item>
          <Form.Item name="objectCode" label={t('permission.objectCode')} rules={[{ required: true }]}>
            <Input placeholder={t('permission.objectCodeExample')} />
          </Form.Item>
          <Space>
            <Form.Item name="canRead" label={t('permission.read')} valuePropName="checked" initialValue={true}><Switch /></Form.Item>
            <Form.Item name="canWrite" label={t('permission.write')} valuePropName="checked"><Switch /></Form.Item>
            <Form.Item name="canExecute" label={t('permission.execute')} valuePropName="checked"><Switch /></Form.Item>
            <Form.Item name="canDelete" label={t('permission.delete')} valuePropName="checked"><Switch /></Form.Item>
          </Space>
          <Form.Item name="description" label={t('permission.description')}>
            <Input placeholder={t('permission.optional')} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={t('permission.newApiKey')}
        open={apiKeyModalOpen}
        onCancel={() => { setApiKeyModalOpen(false); apiKeyForm.resetFields(); }}
        onOk={() => apiKeyForm.submit()}
        okText={t('permission.create')}
        cancelText={t('permission.cancel')}
        width={480}
      >
        <Form form={apiKeyForm} name="permission-api-key" layout="vertical" onFinish={handleCreateApiKey} initialValues={{ roleCode: 'analyst', expiresDays: 365 }}>
          <Form.Item name="name" label={t('permission.apiKeyName')} rules={[{ required: true, message: t('permission.apiKeyNameRequired') }]}>
            <Input placeholder={t('permission.apiKeyNameExample')} maxLength={100} />
          </Form.Item>
          <Form.Item name="roleCode" label={t('permission.role')} rules={[{ required: true }]}>
            <Select options={apiKeyRoles.map(role => ({ value: role, label: role }))} />
          </Form.Item>
          <Form.Item name="expiresDays" label={t('permission.expiresDays')} rules={[{ required: true }]}>
            <Select options={[30, 90, 180, 365, 730].map(days => ({ value: days, label: t('permission.days', { count: days }) }))} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={t('permission.newUser')}
        open={userModalOpen}
        onCancel={() => { setUserModalOpen(false); userForm.resetFields(); }}
        onOk={() => userForm.submit()}
        okText={t('permission.create')}
        cancelText={t('permission.cancel')}
        width={480}
      >
        <Form form={userForm} name="permission-user" layout="vertical" onFinish={handleCreateUser} initialValues={{ roleCode: 'analyst' }}>
          <Form.Item name="username" label={t('permission.username')} rules={[{ required: true, message: t('permission.usernameRequired') }]}>
            <Input autoComplete="off" maxLength={191} />
          </Form.Item>
          <Form.Item name="displayName" label={t('permission.displayName')}>
            <Input maxLength={255} />
          </Form.Item>
          <Form.Item name="password" label={t('permission.initialPassword')} rules={[{ required: true, message: t('permission.passwordRequired') }]}>
            <Input.Password autoComplete="new-password" />
          </Form.Item>
          <Form.Item name="roleCode" label={t('permission.role')} rules={[{ required: true }]}>
            <Select options={userRoles.map(role => ({ value: role, label: role }))} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={t('permission.changeRoleTitle', { username: roleUser?.username ?? '' })}
        open={roleUser != null}
        forceRender
        onCancel={() => { setRoleUser(null); userRoleForm.resetFields(); }}
        onOk={() => userRoleForm.submit()}
        okText={t('permission.save')}
        cancelText={t('permission.cancel')}
        width={440}
      >
        <Form form={userRoleForm} name="permission-user-role" layout="vertical" onFinish={handleChangeUserRole}>
          <Form.Item name="roleCode" label={t('permission.role')} rules={[{ required: true }]}>
            <Select options={userRoles.map((role) => ({ value: role, label: role }))} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={t('permission.resetPasswordTitle', { username: passwordUser?.username ?? '' })}
        open={passwordUser != null}
        forceRender
        onCancel={() => { setPasswordUser(null); passwordForm.resetFields(); }}
        onOk={() => passwordForm.submit()}
        okText={t('permission.resetPasswordSubmit')}
        cancelText={t('permission.cancel')}
        width={460}
      >
        <Alert type="warning" showIcon title={t('permission.resetPasswordWarning')} style={{ marginBottom: 16 }} />
        <Form form={passwordForm} name="permission-password" layout="vertical" onFinish={handleResetPassword}>
          <Form.Item name="newPassword" label={t('permission.newPassword')} rules={[{ required: true, message: t('permission.passwordRequired') }]}>
            <Input.Password autoComplete="new-password" />
          </Form.Item>
        </Form>
      </Modal>

      {createdApiKey && <Modal
        title={t('permission.apiKeySecretTitle')}
        open
        onCancel={() => setCreatedApiKey(null)}
        footer={<Button onClick={() => setCreatedApiKey(null)}>{t('permission.close')}</Button>}
        width={620}
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          title={t('permission.apiKeySecretWarning')}
        />
        <Typography.Paragraph strong>{t('permission.apiKeySecretFor', { name: createdApiKey.name })}</Typography.Paragraph>
        <Typography.Paragraph copyable={{ text: createdApiKey.key }}>
          <Typography.Text code style={{ overflowWrap: 'anywhere' }}>{createdApiKey.key}</Typography.Text>
        </Typography.Paragraph>
        <Typography.Text type="secondary">{t('permission.apiKeySecretUsage')}</Typography.Text>
      </Modal>}
    </div>
  );
};

export default PermissionManager;
