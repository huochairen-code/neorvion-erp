import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { useMemo, useState } from 'react';
import { Dropdown, Input } from 'antd';
import { Check, ChevronDown, LoaderCircle, MessagesSquare, Search, Send, Sparkles, Square, } from 'lucide-react';
function matchesSkill(skill, query) {
    const haystack = `${skill.name} ${skill.skill_key} ${skill.description} ${skill.category}`.toLowerCase();
    return haystack.includes(query.trim().toLowerCase());
}
export function ChatComposer({ value, running, disabled, placeholder, onChange, onSend, onStop, skillMode, skillKey, skills, autoAvailable, onSkillModeChange, onSkillKeyChange, }) {
    const [pickerOpen, setPickerOpen] = useState(false);
    const [skillQuery, setSkillQuery] = useState('');
    const canSend = Boolean(value.trim()) && !disabled && !running && (skillMode !== 'MANUAL' || Boolean(skillKey));
    const selectedSkill = skills.find((item) => item.skill_key === skillKey);
    const visibleSkills = useMemo(() => skills.filter((skill) => matchesSkill(skill, skillQuery)), [skills, skillQuery]);
    const triggerLabel = skillMode === 'AUTO'
        ? '按问题匹配'
        : skillMode === 'NONE'
            ? '普通对话'
            : (selectedSkill?.name ?? '选择 Skill');
    const hint = skillMode === 'NONE'
        ? '不调用 Skill，仍可使用已授权工具'
        : skillMode === 'AUTO'
            ? '系统根据问题选择已启用 Skill'
            : selectedSkill
                ? selectedSkill.description
                : '请从当前租户可运行的 Skill 中选一个';
    const pick = (mode, key) => {
        onSkillModeChange(mode);
        if (key)
            onSkillKeyChange(key);
        setPickerOpen(false);
        setSkillQuery('');
    };
    const optionClass = (active, enabled = true) => `flex w-full items-start gap-2 rounded-[var(--nv-radius-control)] px-2.5 py-2 text-left ${enabled ? 'hover:bg-[var(--nv-bg-layout)]' : 'cursor-not-allowed opacity-50'} ${active ? 'bg-[var(--nv-bg-selected)]' : ''}`;
    return (_jsx("div", { className: "copilot-composer-fade shrink-0 px-4 pb-5", children: _jsxs("div", { className: "copilot-composer mx-auto flex w-full max-w-[var(--nv-chat-max-width)] flex-col gap-2 rounded-[var(--nv-radius-composer)] border border-[color:var(--nv-border)] bg-[var(--nv-bg-container)] p-3 ", children: [_jsxs("div", { className: "flex flex-wrap items-center gap-2", children: [_jsx(Dropdown, { trigger: ['click'], open: pickerOpen, placement: "topLeft", menu: { items: [] }, onOpenChange: (open) => {
                                if (disabled || running)
                                    return;
                                setPickerOpen(open);
                                if (!open)
                                    setSkillQuery('');
                            }, popupRender: () => (_jsxs("div", { className: "w-[min(100vw-2rem,360px)] rounded-[var(--nv-radius-card)] border border-[color:var(--nv-border)] bg-[var(--nv-bg-container)] p-2 copilot-popup-shadow", children: [_jsx(Input, { allowClear: true, size: "small", prefix: _jsx(Search, { size: 13, className: "text-[color:var(--nv-text-secondary)]" }), placeholder: "\u641C\u7D22 Skill \u540D\u79F0\u6216\u7528\u9014", value: skillQuery, onChange: (event) => setSkillQuery(event.target.value) }), _jsxs("div", { className: "mt-2 max-h-72 overflow-y-auto", children: [_jsxs("button", { type: "button", disabled: !autoAvailable, className: optionClass(skillMode === 'AUTO', autoAvailable), onClick: () => autoAvailable && pick('AUTO'), children: [_jsx(Sparkles, { size: 15, className: "mt-0.5 shrink-0 text-[color:var(--nv-primary)]" }), _jsxs("span", { className: "min-w-0 flex-1", children: [_jsx("span", { className: "block text-[13px] font-medium text-[color:var(--nv-text-primary)]", children: "\u6309\u95EE\u9898\u5339\u914D" }), _jsx("span", { className: "mt-0.5 block text-[11px] leading-4 text-[color:var(--nv-text-secondary)]", children: autoAvailable
                                                                    ? '不预先指定，由服务端根据问题选择已启用 Skill'
                                                                    : '当前环境未开放自动匹配' })] }), skillMode === 'AUTO' ? (_jsx(Check, { size: 14, className: "mt-0.5 text-[color:var(--nv-primary)]" })) : null] }), visibleSkills.length ? (_jsx("div", { className: "my-1 border-t border-[color:var(--nv-border)] pt-1", children: visibleSkills.map((skill) => {
                                                    const active = skillMode === 'MANUAL' && skill.skill_key === skillKey;
                                                    return (_jsxs("button", { type: "button", className: optionClass(active), onClick: () => pick('MANUAL', skill.skill_key), children: [_jsx(Sparkles, { size: 15, className: "mt-0.5 shrink-0 text-[color:var(--nv-text-secondary)]" }), _jsxs("span", { className: "min-w-0 flex-1", children: [_jsxs("span", { className: "block text-[13px] font-medium text-[color:var(--nv-text-primary)]", children: [skill.name, _jsxs("span", { className: "ml-1 font-normal text-[color:var(--nv-text-secondary)]", children: ["v", skill.version] })] }), _jsx("span", { className: "mt-0.5 block text-[11px] leading-4 text-[color:var(--nv-text-secondary)]", children: skill.description })] }), active ? (_jsx(Check, { size: 14, className: "mt-0.5 text-[color:var(--nv-primary)]" })) : null] }, skill.skill_key));
                                                }) })) : (_jsx("div", { className: "px-2.5 py-3 text-[12px] leading-5 text-[color:var(--nv-text-secondary)]", children: skills.length === 0
                                                    ? '还没有可手动指定的 Skill。请到 AI 管理中心导入内置模板，审核并启用后，这里会出现具体 Skill 名称。'
                                                    : '没有匹配的 Skill' })), _jsx("div", { className: "border-t border-[color:var(--nv-border)] pt-1", children: _jsxs("button", { type: "button", className: optionClass(skillMode === 'NONE'), onClick: () => pick('NONE'), children: [_jsx(MessagesSquare, { size: 15, className: "mt-0.5 shrink-0 text-[color:var(--nv-text-secondary)]" }), _jsxs("span", { className: "min-w-0 flex-1", children: [_jsx("span", { className: "block text-[13px] font-medium text-[color:var(--nv-text-primary)]", children: "\u666E\u901A\u5BF9\u8BDD" }), _jsx("span", { className: "mt-0.5 block text-[11px] leading-4 text-[color:var(--nv-text-secondary)]", children: "\u4E0D\u8C03\u7528 Skill\uFF0C\u4ECD\u53EF\u4F7F\u7528\u5DF2\u6388\u6743\u5DE5\u5177" })] }), skillMode === 'NONE' ? (_jsx(Check, { size: 14, className: "mt-0.5 text-[color:var(--nv-primary)]" })) : null] }) })] })] })), children: _jsxs("button", { type: "button", disabled: disabled || running, className: "inline-flex max-w-full items-center gap-1.5 rounded-[var(--nv-radius-control)] border border-[color:var(--nv-border)] bg-[var(--nv-bg-layout)] px-2.5 py-1 text-xs font-medium text-[color:var(--nv-text-primary)] hover:border-[color:var(--nv-primary)] hover:bg-[var(--nv-bg-selected)] disabled:cursor-not-allowed disabled:opacity-50", "aria-label": "\u9009\u62E9 Skill", children: [skillMode === 'NONE' ? (_jsx(MessagesSquare, { size: 13, className: "shrink-0 text-[color:var(--nv-text-secondary)]" })) : (_jsx(Sparkles, { size: 13, className: "shrink-0 text-[color:var(--nv-primary)]" })), _jsx("span", { className: "truncate", children: triggerLabel }), _jsx(ChevronDown, { size: 12, className: "shrink-0 text-[color:var(--nv-text-secondary)]" })] }) }), _jsx("span", { className: "min-w-0 flex-1 text-[11px] leading-4 text-[color:var(--nv-text-secondary)]", children: hint })] }), _jsxs("div", { className: "flex items-end gap-2", children: [_jsx("textarea", { value: value, disabled: disabled || running, rows: 1, placeholder: placeholder, onChange: (event) => onChange(event.target.value), onKeyDown: (event) => {
                                if (event.key === 'Enter' && !event.shiftKey) {
                                    event.preventDefault();
                                    if (canSend)
                                        onSend();
                                }
                            }, className: "max-h-36 min-h-[44px] flex-1 resize-none bg-transparent px-2 py-2 text-sm leading-6 text-[color:var(--nv-text-primary)] outline-none placeholder:text-[color:var(--nv-text-disabled)] disabled:cursor-not-allowed" }), running ? (_jsx("button", { type: "button", onClick: onStop, className: "copilot-stop-btn shrink-0", style: {
                                color: 'var(--nv-error)',
                                background: 'color-mix(in srgb, var(--nv-error) 12%, var(--nv-bg-container))',
                                border: '1px solid color-mix(in srgb, var(--nv-error) 35%, var(--nv-bg-container))',
                            }, "aria-label": "\u505C\u6B62\u751F\u6210", children: _jsx(Square, { size: 14, color: "currentColor", fill: "currentColor" }) })) : (_jsx("button", { type: "button", disabled: !canSend, onClick: onSend, className: "copilot-accent-btn h-10 w-10 shrink-0 rounded-[var(--nv-radius-control)]", style: {
                                color: 'var(--nv-primary-text)',
                                background: 'var(--nv-primary)',
                            }, "aria-label": "\u53D1\u9001", children: disabled ? _jsx(LoaderCircle, { size: 16, className: "animate-spin" }) : _jsx(Send, { size: 16 }) }))] })] }) }));
}
