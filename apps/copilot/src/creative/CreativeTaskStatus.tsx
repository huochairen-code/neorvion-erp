import { CREATIVE_STATUS_LABEL, creativeStatusTone } from '@/creative/status';

export function CreativeTaskStatus({ status, extra }: { status: string; extra?: string }) {
  return (
    <div className={`cw-status is-${creativeStatusTone(status)}`}>
      <strong>{CREATIVE_STATUS_LABEL[status] ?? status}</strong>
      {extra ? <span>{extra}</span> : null}
    </div>
  );
}
