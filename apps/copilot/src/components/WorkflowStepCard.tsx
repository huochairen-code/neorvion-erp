import { Card } from 'antd';
import type { WorkflowStep } from '@/types';
import { WorkflowStatus } from './WorkflowStatus';

export function WorkflowStepCard({ value }: { value: WorkflowStep }) {
  return (
    <Card size="small" title={<span>{value.step_key} <WorkflowStatus value={value.status} /></span>}>
      <div style={{ fontSize: 12, color: 'var(--nv-text-secondary)' }}>
        {value.step_type} · 尝试 {value.attempt_count}
      </div>
      {value.error_code ? (
        <div style={{ marginTop: 8, fontSize: 13, color: 'var(--nv-error)' }}>错误：{value.error_code}</div>
      ) : null}
    </Card>
  );
}
