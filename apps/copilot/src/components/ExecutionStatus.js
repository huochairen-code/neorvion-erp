import { jsx as _jsx } from "react/jsx-runtime";
import { Tag } from 'antd';
const colors = { PENDING_CONFIRMATION: 'gold', WAITING_APPROVAL: 'orange', APPROVED: 'cyan', EXECUTING: 'processing', SUCCEEDED: 'green', FAILED: 'red', UNKNOWN: 'purple', RECONCILING: 'processing', REJECTED: 'red', CANCELLED: 'default', EXPIRED: 'default' };
const labels = { PENDING_CONFIRMATION: '待确认', WAITING_APPROVAL: '待审批', APPROVED: '已批准待执行', EXECUTING: '执行中', SUCCEEDED: '已成功', FAILED: '执行失败', UNKNOWN: '正在确认 ERP 实际结果', RECONCILING: '对账中', REJECTED: '已拒绝', CANCELLED: '已取消', EXPIRED: '已过期' };
export function ExecutionStatus({ value }) { return _jsx(Tag, { color: colors[value], children: labels[value] }); }
