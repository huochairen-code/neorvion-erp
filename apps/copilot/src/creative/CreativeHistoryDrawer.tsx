import { Drawer, Empty } from 'antd';
import type { ReactNode } from 'react';
import { MaterialThumbnail } from '@/creative/MaterialThumbnail';
import { CREATIVE_STATUS_LABEL } from '@/creative/status';

export interface CreativeHistoryItem {
  id: number;
  prompt: string;
  status: string;
  created_at: string;
  thumbId?: number;
}

interface CreativeHistoryDrawerProps {
  open: boolean;
  title?: string;
  items: CreativeHistoryItem[];
  activeId?: number | null;
  extra?: ReactNode;
  onClose: () => void;
  onSelect: (id: number) => void;
}

export function CreativeHistoryDrawer({
  open,
  title = '近期任务',
  items,
  activeId,
  extra,
  onClose,
  onSelect,
}: CreativeHistoryDrawerProps) {
  return (
    <Drawer title={title} open={open} onClose={onClose} width={360} destroyOnHidden>
      {extra}
      {items.length === 0 ? (
        <Empty description="暂无任务" />
      ) : (
        <div className="cw-history-list">
          {items.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`cw-history-item ${activeId === item.id ? 'is-active' : ''}`}
              onClick={() => onSelect(item.id)}
            >
              <div className="cw-history-thumb">
                {item.thumbId ? (
                  <MaterialThumbnail id={item.thumbId} alt={item.prompt} fit="cover" />
                ) : (
                  <span>{CREATIVE_STATUS_LABEL[item.status] ?? item.status}</span>
                )}
              </div>
              <div className="min-w-0">
                <div className="cw-history-prompt">{item.prompt || '未命名任务'}</div>
                <div className="cw-history-meta">
                  {CREATIVE_STATUS_LABEL[item.status] ?? item.status} ·{' '}
                  {new Date(item.created_at).toLocaleString()}
                </div>
              </div>
            </button>
          ))}
        </div>
      )}
    </Drawer>
  );
}
