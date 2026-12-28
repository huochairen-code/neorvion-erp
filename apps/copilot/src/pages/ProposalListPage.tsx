import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Card, Empty, Skeleton } from 'antd';
import { listProposals } from '@/api/proposals';
import { listExecutions } from '@/api/executions';
import { ProposalCard } from '@/components/ProposalCard';
import { useCopilotStore } from '@/store';

export function ProposalListPage() {
  const tenantId = useCopilotStore((s) => s.tenantId);
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ['tenant', tenantId, 'action-proposals'],
    queryFn: ({ signal }) => listProposals(signal),
    enabled: tenantId != null,
  });
  const executions = useQuery({
    queryKey: ['tenant', tenantId, 'action-executions'],
    queryFn: ({ signal }) => listExecutions(signal),
    enabled: tenantId != null,
  });
  return (
    <Card
      className="nv-page-section"
      title="业务草稿"
      extra={
        <span style={{ color: 'var(--nv-text-secondary)', fontSize: 13 }}>
          草稿本身不会写入 ERP；只有人工确认、必要审批和最终复核通过后才创建 ERP 草稿单据。
        </span>
      }
    >
      {query.isPending ? (
        <Skeleton active />
      ) : query.data?.items.length ? (
        <div className="nv-stack">
          {query.data.items.map((item) => (
            <ProposalCard
              key={item.id}
              value={item}
              initialExecution={executions.data?.items.find(
                (entry) => entry.proposal_id === item.id && entry.proposal_revision === item.current_revision,
              )}
              onChanged={() =>
                void Promise.all([
                  client.invalidateQueries({ queryKey: ['tenant', tenantId, 'action-proposals'] }),
                  client.invalidateQueries({ queryKey: ['tenant', tenantId, 'action-executions'] }),
                ])
              }
            />
          ))}
        </div>
      ) : (
        <Empty description="暂无业务草稿" />
      )}
    </Card>
  );
}
