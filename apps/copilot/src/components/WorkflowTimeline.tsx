import { Timeline } from 'antd';
import type { WorkflowEvent } from '@/types';

export function WorkflowTimeline({ items }: { items: WorkflowEvent[] }) {
  return (
    <Timeline
      items={items.map((x) => ({
        children: (
          <div>
            <div style={{ fontSize: 13, fontWeight: 600 }}>{x.event_type}</div>
            <div style={{ fontSize: 12, color: 'var(--nv-text-secondary)' }}>
              {new Date(x.created_at).toLocaleString()}
            </div>
          </div>
        ),
      }))}
    />
  );
}
