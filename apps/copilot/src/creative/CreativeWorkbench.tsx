import { Button } from 'antd';
import { History, type LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';

interface CreativeWorkbenchProps {
  title: string;
  icon: LucideIcon;
  hint?: ReactNode;
  historyLabel?: string;
  onOpenHistory?: () => void;
  params: ReactNode;
  stage: ReactNode;
}

export function CreativeWorkbench({
  title,
  icon: Icon,
  hint,
  historyLabel = '近期任务',
  onOpenHistory,
  params,
  stage,
}: CreativeWorkbenchProps) {
  return (
    <div className="cw">
      <aside className="cw-params copilot-scroll">
        <div className="cw-params-head">
          <div className="cw-title">
            <Icon size={16} />
            {title}
          </div>
          {onOpenHistory ? (
            <Button size="small" icon={<History size={14} />} onClick={onOpenHistory}>
              {historyLabel}
            </Button>
          ) : null}
        </div>
        {hint ? <p className="cw-hint">{hint}</p> : null}
        {params}
      </aside>
      <section className="cw-stage copilot-scroll">{stage}</section>
    </div>
  );
}
