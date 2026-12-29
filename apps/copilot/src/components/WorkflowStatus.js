import { jsx as _jsx } from "react/jsx-runtime";
import { Tag } from 'antd';
const COLORS = { SUCCEEDED: 'green', RUNNING: 'blue', QUEUED: 'cyan', WAITING_INPUT: 'orange', WAITING_CONFIRMATION: 'gold', WAITING_APPROVAL: 'purple', RECONCILING: 'geekblue', PAUSED: 'default', FAILED: 'red', NEEDS_MANUAL_INTERVENTION: 'volcano', CANCELLED: 'default' };
export function WorkflowStatus({ value }) { return _jsx(Tag, { color: COLORS[value] ?? 'default', children: value }); }
