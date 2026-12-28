import { Button, Card, Descriptions, Skeleton, message } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { cancelWorkflow, getWorkflow, resumeWorkflow, retryWorkflow } from '@/api/workflows';
import { WorkflowRecoveryPanel } from '@/components/WorkflowRecoveryPanel';
import { WorkflowStatus } from '@/components/WorkflowStatus';
import { WorkflowStepCard } from '@/components/WorkflowStepCard';
import { WorkflowTimeline } from '@/components/WorkflowTimeline';
export function WorkflowDetailPage() {
  const id = Number(useParams().id);
  const nav = useNavigate();
  const [busy, setBusy] = useState(false);
  const q = useQuery({
    queryKey: ['workflow', id],
    queryFn: ({ signal }) => getWorkflow(id, signal),
    enabled: Number.isInteger(id) && id > 0,
    refetchInterval: (x) =>
      ['RUNNING', 'QUEUED', 'RECONCILING'].includes(x.state.data?.status ?? '') ? 3000 : false,
  });
  const x = q.data;
  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await work();
      await q.refetch();
    } catch (e) {
      message.error(e instanceof Error ? e.message : '操作失败');
    } finally {
      setBusy(false);
    }
  };
  if (q.isPending)
    return (
      <div className="nv-page-body copilot-scroll">
        <section className="nv-page">
          <Card className="nv-page-section">
            <Skeleton active />
          </Card>
        </section>
      </div>
    );
  if (!x)
    return (
      <div className="nv-page-body copilot-scroll">
        <section className="nv-page">
          <header className="nv-page-header">
            <div>
              <h1>工作流详情</h1>
              <p>工作流不存在。</p>
            </div>
          </header>
        </section>
      </div>
    );
  return (
    <div className="nv-page-body copilot-scroll">
      <section className="nv-page">
        <header className="nv-page-header">
          <div>
            <h1>Workflow #{x.id}</h1>
            <p>确定性步骤、人工等待和 V6 受控执行。</p>
          </div>
          <div className="nv-actions">
            <WorkflowStatus value={x.status} />
            <Button onClick={() => nav('/tasks?tab=workflows')}>返回我的任务</Button>
          </div>
        </header>
        <Card className="nv-page-section">
        <Descriptions
          bordered
          column={1}
          items={[
            { key: 'type', label: '类型', children: x.workflow_type },
            { key: 'step', label: '当前步骤', children: x.current_step },
            { key: 'proposal', label: 'Proposal', children: x.proposal_id ?? '—' },
            { key: 'execution', label: 'Execution', children: x.execution_id ?? '—' },
            {
              key: 'result',
              label: '安全结果摘要',
              children: (
                <pre className="nv-code-plain">
                  {JSON.stringify(x.result_summary, null, 2)}
                </pre>
              ),
            },
          ]}
        />
        </Card>
        <Card title="恢复与人工输入" className="nv-page-section">
          <WorkflowRecoveryPanel
            value={x}
            busy={busy}
            onResume={(v) => void run(() => resumeWorkflow(id, v))}
            onRetry={() => void run(() => retryWorkflow(id))}
            onCancel={() => void run(() => cancelWorkflow(id))}
          />
        </Card>
        <Card title="步骤" className="nv-page-section">
        <div className="nv-stat-grid">
          {x.steps.map((s) => (
            <WorkflowStepCard key={s.id} value={s} />
          ))}
        </div>
        </Card>
        <Card title="事件" className="nv-page-section">
        <WorkflowTimeline items={x.events} />
        </Card>
      </section>
    </div>
  );
}
