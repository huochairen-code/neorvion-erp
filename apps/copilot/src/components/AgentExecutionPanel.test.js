import { jsx as _jsx } from "react/jsx-runtime";
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { AgentExecutionPanel } from './AgentExecutionPanel';
describe('AgentExecutionPanel', () => {
    it('renders parallel agent statuses from real trace data', () => {
        const html = renderToStaticMarkup(_jsx(AgentExecutionPanel, { runs: [{
                    id: 1, graph_type: 'MULTI_AGENT', status: 'DEGRADED', route_reason: '跨领域', total_duration_ms: 10,
                    tasks: [
                        { agent_name: 'sales_agent', task_id: 'sales-1', status: 'SUCCEEDED', duration_ms: 4, model_calls: 1, tool_calls: 2, evidence_count: 1, error_code: null },
                        { agent_name: 'inventory_agent', task_id: 'inventory-1', status: 'FAILED', duration_ms: 5, model_calls: 1, tool_calls: 1, evidence_count: 0, error_code: 50288 },
                    ],
                }] }));
        expect(html).toContain('Sales Agent');
        expect(html).toContain('Inventory Agent');
        expect(html).toContain('多 Agent 协作');
        expect(html).toContain('部分任务未完成');
        expect(html).not.toContain('MULTI_AGENT');
        expect(html).not.toContain('DEGRADED');
    });
    it('shows policy termination and trace without a Harness admin page', () => {
        const html = renderToStaticMarkup(_jsx(AgentExecutionPanel, { runs: [{
                    id: 2, graph_type: 'SINGLE_AGENT', status: 'FAILED', route_reason: null, total_duration_ms: 80,
                    tasks: [{ agent_name: 'sales_agent', task_id: 'sales-1', status: 'FAILED', duration_ms: 80, model_calls: 12, tool_calls: 0, evidence_count: 0, error_code: 42978 }],
                    request_id: 'req-trace', model_calls: 12, tool_calls: 0, error_code: 42978,
                }] }));
        expect(html).toContain('策略终止：执行额度已用完');
        expect(html).toContain('Trace req-trace');
        expect(html).toContain('模型 12');
        expect(html).not.toContain('Harness');
    });
    it('未完成路由的 PENDING 空 Run 不展示 Agent 协作区域', () => {
        const html = renderToStaticMarkup(_jsx(AgentExecutionPanel, { runs: [{
                    id: 53, graph_type: 'PENDING', status: 'INTERRUPTED', route_reason: null, total_duration_ms: null, tasks: [],
                }] }));
        expect(html).toBe('');
        expect(html).not.toContain('PENDING');
        expect(html).not.toContain('INTERRUPTED');
        expect(html).not.toContain('Agent 协作');
    });
    it('shows budget remaining, loop stop and cancel without a new admin page', () => {
        const html = renderToStaticMarkup(_jsx(AgentExecutionPanel, { runs: [{
                    id: 3, graph_type: 'SINGLE_AGENT', status: 'CANCELLED', route_reason: null, total_duration_ms: 40,
                    tasks: [],
                    request_id: 'req-loop', model_calls: 2, max_model_calls: 4, tool_calls: 3, max_tool_calls: 8,
                    graph_steps: 5, retry_attempts: 1, stop_reason: 'LOOP_DETECTED', loop_kind: 'identical_tool',
                    interrupt_reason: 'cancel_requested', error_code: 42980,
                }] }));
        expect(html).toContain('模型 2/4');
        expect(html).toContain('工具 3/8');
        expect(html).toContain('图步数 5');
        expect(html).toContain('检测到重复查询且没有新进展');
        expect(html).toContain('identical_tool');
        expect(html).toContain('取消请求已接收');
    });
});
