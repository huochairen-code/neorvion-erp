import { jsx as _jsx } from "react/jsx-runtime";
import { Modal, Tabs } from 'antd';
import { ProposalEditor } from './ProposalEditor';
import { RevisionHistory } from './RevisionHistory';
import { ValidationResult } from './ValidationResult';
export function ProposalDetail({ open, proposal, busy, onClose, onSave }) {
    const immutable = proposal.status === 'CANCELLED' || proposal.status === 'EXPIRED';
    return _jsx(Modal, { width: 760, open: open, onCancel: onClose, footer: null, title: `业务草稿 #${proposal.id}`, destroyOnHidden: true, children: _jsx(Tabs, { items: [
                { key: 'edit', label: '草稿内容', children: _jsx(ProposalEditor, { proposal: proposal, disabled: busy || immutable, onSave: onSave }) },
                { key: 'validation', label: '预检结果', children: _jsx(ValidationResult, { value: proposal.validation }) },
                { key: 'history', label: '版本历史', children: _jsx(RevisionHistory, { proposalId: proposal.id }) },
            ] }) });
}
