import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Descriptions, Space, Switch, Table, Tabs, Tag, Typography } from 'antd';
import { getAIOperations, getAIUsage, getGovernancePolicy, getTenantQuota, listGovernanceAudits, listModels, listProviders, previewRetention, probeProvider, updateGovernancePolicy, } from '@/api/governance';
import { useCopilotStore } from '@/store';
const { Text, Title } = Typography;
export default function GovernanceCenterPage({ canManage }) {
    const tenantId = useCopilotStore((s) => s.tenantId);
    const query = useQueryClient();
    const providers = useQuery({ queryKey: ['tenant', tenantId, 'ai-providers'], queryFn: ({ signal }) => listProviders(signal) });
    const models = useQuery({ queryKey: ['tenant', tenantId, 'ai-models'], queryFn: ({ signal }) => listModels(signal) });
    const policy = useQuery({ queryKey: ['tenant', tenantId, 'ai-policy'], queryFn: ({ signal }) => getGovernancePolicy(signal) });
    const quota = useQuery({ queryKey: ['tenant', tenantId, 'ai-quota'], queryFn: ({ signal }) => getTenantQuota(signal) });
    const usage = useQuery({ queryKey: ['tenant', tenantId, 'ai-usage'], queryFn: ({ signal }) => getAIUsage(signal) });
    const operations = useQuery({ queryKey: ['tenant', tenantId, 'ai-operations'], queryFn: ({ signal }) => getAIOperations(signal), refetchInterval: 30_000 });
    const audits = useQuery({ queryKey: ['tenant', tenantId, 'ai-audits'], queryFn: ({ signal }) => listGovernanceAudits(signal) });
    const probe = useMutation({ mutationFn: probeProvider, onSuccess: () => void query.invalidateQueries({ queryKey: ['tenant', tenantId, 'ai-providers'] }) });
    const savePolicy = useMutation({
        mutationFn: (value) => updateGovernancePolicy(value),
        onSuccess: () => void query.invalidateQueries({ queryKey: ['tenant', tenantId, 'ai-policy'] }),
    });
    const retention = useMutation({ mutationFn: previewRetention });
    const policyToggle = (key, checked) => {
        if (!policy.data)
            return;
        savePolicy.mutate({
            allowed_provider_codes: policy.data.allowed_provider_codes,
            allowed_model_names: policy.data.allowed_model_names,
            allowed_agents: policy.data.allowed_agents,
            allowed_tools: policy.data.allowed_tools,
            multi_agent_enabled: policy.data.multi_agent_enabled,
            insight_analysis_enabled: policy.data.insight_analysis_enabled,
            live_evaluation_enabled: policy.data.live_evaluation_enabled,
            max_context_tokens: policy.data.max_context_tokens,
            trace_retention_days: policy.data.trace_retention_days,
            conversation_retention_days: policy.data.conversation_retention_days,
            [key]: checked,
        });
    };
    const operationItems = Object.entries(operations.data ?? {}).map(([key, value]) => ({ key, value }));
    return (_jsx("section", { className: "nv-page", children: _jsx(Tabs, { items: [
                { key: 'operations', label: '运行态势', children: _jsxs(Space, { direction: "vertical", className: "w-full", size: "middle", children: [_jsx(Alert, { type: "info", showIcon: true, message: "30 \u79D2\u81EA\u52A8\u5237\u65B0\uFF1B\u8FD9\u91CC\u53EA\u5C55\u793A\u5B89\u5168\u805A\u5408\u6307\u6807\uFF0C\u4E0D\u5C55\u793A Prompt\u3001\u5BC6\u94A5\u6216\u601D\u7EF4\u8FC7\u7A0B\u3002" }), _jsx("div", { className: "nv-stat-grid", children: operationItems.map((item) => _jsxs(Card, { className: "nv-page-section", children: [_jsx(Text, { type: "secondary", children: item.key }), _jsx(Title, { level: 3, children: item.value })] }, item.key)) })] }) },
                { key: 'models', label: '模型与 Provider', children: _jsxs(Space, { direction: "vertical", className: "w-full", size: "middle", children: [_jsx(Table, { rowKey: "id", loading: providers.isPending, dataSource: providers.data ?? [], pagination: false, columns: [
                                    { title: 'Provider', dataIndex: 'display_name' },
                                    { title: '地址', dataIndex: 'base_url' },
                                    { title: '密钥', render: (_, row) => _jsxs(Tag, { color: row.secret_configured ? 'green' : 'orange', children: [row.secret_env_name, " \u00B7 ", row.secret_configured ? '已配置' : '未配置'] }) },
                                    { title: '探测', render: (_, row) => _jsxs(Space, { children: [_jsx(Tag, { children: row.last_probe_status }), canManage && _jsx(Button, { size: "small", loading: probe.isPending, onClick: () => probe.mutate(row.id), children: "\u63A2\u6D4B" })] }) },
                                    { title: '状态', dataIndex: 'status' },
                                ] }), _jsx(Table, { rowKey: "id", loading: models.isPending, dataSource: models.data ?? [], pagination: false, columns: [
                                    { title: '模型', dataIndex: 'model_name' }, { title: '用途', render: (_, row) => row.purposes.map((x) => _jsx(Tag, { children: x }, x)) },
                                    { title: '上下文', dataIndex: 'context_window' }, { title: '工具调用', render: (_, row) => row.supports_tools ? '支持' : '不支持' },
                                ] })] }) },
                { key: 'budget', label: '用量与预算', children: _jsxs(Space, { direction: "vertical", className: "w-full", children: [_jsx(Descriptions, { bordered: true, column: 2, items: quota.data ? Object.entries(quota.data).filter(([key]) => key !== 'id').map(([key, value]) => ({ key, label: key, children: String(value ?? '未知') })) : [] }), _jsx(Card, { title: "\u672C\u6708\u771F\u5B9E ModelCall \u6C47\u603B", children: _jsx("pre", { className: "nv-code-plain", children: JSON.stringify(usage.data ?? {}, null, 2) }) }), _jsx(Text, { type: "secondary", children: "Provider \u672A\u8FD4\u56DE Token \u6216\u672A\u914D\u7F6E\u4EF7\u683C\u65F6\u660E\u786E\u663E\u793A\u672A\u77E5\uFF0C\u4E0D\u6309\u5B57\u7B26\u6570\u4F2A\u9020\u8D26\u5355\u3002" })] }) },
                { key: 'policy', label: '策略与安全', children: _jsxs(Space, { direction: "vertical", className: "w-full", children: [['multi_agent_enabled', 'insight_analysis_enabled', 'live_evaluation_enabled'].map((key) => _jsx(Card, { size: "small", children: _jsxs(Space, { children: [_jsx(Switch, { disabled: !canManage, checked: Boolean(policy.data?.[key]), loading: savePolicy.isPending, onChange: (value) => policyToggle(key, value) }), _jsx(Text, { children: key })] }) }, key)), _jsx(Alert, { type: "warning", showIcon: true, message: "LIVE \u8BC4\u6D4B\u4E0E\u6D1E\u5BDF\u5206\u6790\u9ED8\u8BA4\u5173\u95ED\uFF1B\u542F\u7528\u7B56\u7565\u4ECD\u4E0D\u4F1A\u7ED5\u8FC7\u670D\u52A1\u8EAB\u4EFD\u3001\u914D\u989D\u548C\u53EA\u8BFB\u5DE5\u5177\u8FB9\u754C\u3002" })] }) },
                { key: 'audit', label: '审计与数据', children: _jsxs(Space, { direction: "vertical", className: "w-full", children: [_jsx(Button, { disabled: !canManage, loading: retention.isPending, onClick: () => retention.mutate(), children: "\u8FD0\u884C\u4FDD\u7559\u7B56\u7565 Dry Run" }), retention.data && _jsx(Card, { children: _jsx("pre", { className: "nv-code-plain", children: JSON.stringify(retention.data, null, 2) }) }), _jsx(Table, { rowKey: (row) => String(row.id), loading: audits.isPending, dataSource: audits.data ?? [], columns: [
                                    { title: '时间', dataIndex: 'created_at' }, { title: '操作', dataIndex: 'action' }, { title: '对象', dataIndex: 'target_type' }, { title: '结果', dataIndex: 'outcome' },
                                ] })] }) },
            ] }) }));
}
