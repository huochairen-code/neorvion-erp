export const CREATIVE_STATUS_LABEL: Record<string, string> = {
  PENDING: '排队中',
  SUBMITTING: '正在提交',
  RUNNING: '生成中',
  IMPORTING: '图片入库中',
  SUCCEEDED: '已完成',
  PARTIAL_SUCCESS: '部分成功',
  FAILED: '失败',
  CANCELLED: '已取消',
  SUBMISSION_UNKNOWN: '提交结果不确定',
};

export const ADS_STATUS_LABEL: Record<string, string> = {
  DRAFT: '草稿',
  PLANNING: '正在生成文案',
  PLAN_READY: '方案待确认',
  IMAGE_GENERATING: '图片生成中',
  COMPLETED: '已完成',
  PARTIAL_SUCCESS: '部分成功',
  FAILED: '失败',
};

export function creativeStatusTone(status: string): 'ok' | 'warn' | 'err' | 'busy' {
  if (status === 'SUCCEEDED' || status === 'COMPLETED') return 'ok';
  if (status === 'PARTIAL_SUCCESS' || status === 'SUBMISSION_UNKNOWN' || status === 'PLAN_READY')
    return 'warn';
  if (status === 'FAILED' || status === 'CANCELLED') return 'err';
  return 'busy';
}
