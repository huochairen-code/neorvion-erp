import { useMemo, useState } from 'react';
import { Dropdown, Input } from 'antd';
import {
  Check,
  ChevronDown,
  LoaderCircle,
  MessagesSquare,
  Search,
  Send,
  Sparkles,
  Square,
} from 'lucide-react';
import type { RunnableSkill } from '@/api/ecosystem';

type SkillMode = 'AUTO' | 'MANUAL' | 'NONE';

function matchesSkill(skill: RunnableSkill, query: string) {
  const haystack =
    `${skill.name} ${skill.skill_key} ${skill.description} ${skill.category}`.toLowerCase();
  return haystack.includes(query.trim().toLowerCase());
}

export function ChatComposer({
  value,
  running,
  disabled,
  placeholder,
  onChange,
  onSend,
  onStop,
  skillMode,
  skillKey,
  skills,
  autoAvailable,
  onSkillModeChange,
  onSkillKeyChange,
}: {
  value: string;
  running: boolean;
  disabled?: boolean;
  placeholder: string;
  onChange: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
  skillMode: SkillMode;
  skillKey?: string;
  skills: RunnableSkill[];
  autoAvailable: boolean;
  onSkillModeChange: (value: SkillMode) => void;
  onSkillKeyChange: (value: string) => void;
}) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const [skillQuery, setSkillQuery] = useState('');
  const canSend =
    Boolean(value.trim()) && !disabled && !running && (skillMode !== 'MANUAL' || Boolean(skillKey));
  const selectedSkill = skills.find((item) => item.skill_key === skillKey);
  const visibleSkills = useMemo(
    () => skills.filter((skill) => matchesSkill(skill, skillQuery)),
    [skills, skillQuery],
  );
  const triggerLabel =
    skillMode === 'AUTO'
      ? '按问题匹配'
      : skillMode === 'NONE'
        ? '普通对话'
        : (selectedSkill?.name ?? '选择 Skill');
  const hint =
    skillMode === 'NONE'
      ? '不调用 Skill，仍可使用已授权工具'
      : skillMode === 'AUTO'
        ? '系统根据问题选择已启用 Skill'
        : selectedSkill
          ? selectedSkill.description
          : '请从当前租户可运行的 Skill 中选一个';

  const pick = (mode: SkillMode, key?: string) => {
    onSkillModeChange(mode);
    if (key) onSkillKeyChange(key);
    setPickerOpen(false);
    setSkillQuery('');
  };

  const optionClass = (active: boolean, enabled = true) =>
    `flex w-full items-start gap-2 rounded-[var(--nv-radius-control)] px-2.5 py-2 text-left ${
      enabled ? 'hover:bg-[var(--nv-bg-layout)]' : 'cursor-not-allowed opacity-50'
    } ${active ? 'bg-[var(--nv-bg-selected)]' : ''}`;

  return (
    <div className="copilot-composer-fade shrink-0 px-4 pb-5">
      <div className="copilot-composer mx-auto flex w-full max-w-[var(--nv-chat-max-width)] flex-col gap-2 rounded-[var(--nv-radius-composer)] border border-[color:var(--nv-border)] bg-[var(--nv-bg-container)] p-3 ">
        <div className="flex flex-wrap items-center gap-2">
          <Dropdown
            trigger={['click']}
            open={pickerOpen}
            placement="topLeft"
            menu={{ items: [] }}
            onOpenChange={(open) => {
              if (disabled || running) return;
              setPickerOpen(open);
              if (!open) setSkillQuery('');
            }}
            popupRender={() => (
              <div className="w-[min(100vw-2rem,360px)] rounded-[var(--nv-radius-card)] border border-[color:var(--nv-border)] bg-[var(--nv-bg-container)] p-2 copilot-popup-shadow">
                <Input
                  allowClear
                  size="small"
                  prefix={<Search size={13} className="text-[color:var(--nv-text-secondary)]" />}
                  placeholder="搜索 Skill 名称或用途"
                  value={skillQuery}
                  onChange={(event) => setSkillQuery(event.target.value)}
                />
                <div className="mt-2 max-h-72 overflow-y-auto">
                  <button
                    type="button"
                    disabled={!autoAvailable}
                    className={optionClass(skillMode === 'AUTO', autoAvailable)}
                    onClick={() => autoAvailable && pick('AUTO')}
                  >
                    <Sparkles
                      size={15}
                      className="mt-0.5 shrink-0 text-[color:var(--nv-primary)]"
                    />
                    <span className="min-w-0 flex-1">
                      <span className="block text-[13px] font-medium text-[color:var(--nv-text-primary)]">
                        按问题匹配
                      </span>
                      <span className="mt-0.5 block text-[11px] leading-4 text-[color:var(--nv-text-secondary)]">
                        {autoAvailable
                          ? '不预先指定，由服务端根据问题选择已启用 Skill'
                          : '当前环境未开放自动匹配'}
                      </span>
                    </span>
                    {skillMode === 'AUTO' ? (
                      <Check size={14} className="mt-0.5 text-[color:var(--nv-primary)]" />
                    ) : null}
                  </button>
                  {visibleSkills.length ? (
                    <div className="my-1 border-t border-[color:var(--nv-border)] pt-1">
                      {visibleSkills.map((skill) => {
                        const active = skillMode === 'MANUAL' && skill.skill_key === skillKey;
                        return (
                          <button
                            key={skill.skill_key}
                            type="button"
                            className={optionClass(active)}
                            onClick={() => pick('MANUAL', skill.skill_key)}
                          >
                            <Sparkles
                              size={15}
                              className="mt-0.5 shrink-0 text-[color:var(--nv-text-secondary)]"
                            />
                            <span className="min-w-0 flex-1">
                              <span className="block text-[13px] font-medium text-[color:var(--nv-text-primary)]">
                                {skill.name}
                                <span className="ml-1 font-normal text-[color:var(--nv-text-secondary)]">
                                  v{skill.version}
                                </span>
                              </span>
                              <span className="mt-0.5 block text-[11px] leading-4 text-[color:var(--nv-text-secondary)]">
                                {skill.description}
                              </span>
                            </span>
                            {active ? (
                              <Check size={14} className="mt-0.5 text-[color:var(--nv-primary)]" />
                            ) : null}
                          </button>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="px-2.5 py-3 text-[12px] leading-5 text-[color:var(--nv-text-secondary)]">
                      {skills.length === 0
                        ? '还没有可手动指定的 Skill。请到 AI 管理中心导入内置模板，审核并启用后，这里会出现具体 Skill 名称。'
                        : '没有匹配的 Skill'}
                    </div>
                  )}
                  <div className="border-t border-[color:var(--nv-border)] pt-1">
                    <button
                      type="button"
                      className={optionClass(skillMode === 'NONE')}
                      onClick={() => pick('NONE')}
                    >
                      <MessagesSquare
                        size={15}
                        className="mt-0.5 shrink-0 text-[color:var(--nv-text-secondary)]"
                      />
                      <span className="min-w-0 flex-1">
                        <span className="block text-[13px] font-medium text-[color:var(--nv-text-primary)]">
                          普通对话
                        </span>
                        <span className="mt-0.5 block text-[11px] leading-4 text-[color:var(--nv-text-secondary)]">
                          不调用 Skill，仍可使用已授权工具
                        </span>
                      </span>
                      {skillMode === 'NONE' ? (
                        <Check size={14} className="mt-0.5 text-[color:var(--nv-primary)]" />
                      ) : null}
                    </button>
                  </div>
                </div>
              </div>
            )}
          >
            <button
              type="button"
              disabled={disabled || running}
              className="inline-flex max-w-full items-center gap-1.5 rounded-[var(--nv-radius-control)] border border-[color:var(--nv-border)] bg-[var(--nv-bg-layout)] px-2.5 py-1 text-xs font-medium text-[color:var(--nv-text-primary)] hover:border-[color:var(--nv-primary)] hover:bg-[var(--nv-bg-selected)] disabled:cursor-not-allowed disabled:opacity-50"
              aria-label="选择 Skill"
            >
              {skillMode === 'NONE' ? (
                <MessagesSquare
                  size={13}
                  className="shrink-0 text-[color:var(--nv-text-secondary)]"
                />
              ) : (
                <Sparkles size={13} className="shrink-0 text-[color:var(--nv-primary)]" />
              )}
              <span className="truncate">{triggerLabel}</span>
              <ChevronDown size={12} className="shrink-0 text-[color:var(--nv-text-secondary)]" />
            </button>
          </Dropdown>
          <span className="min-w-0 flex-1 text-[11px] leading-4 text-[color:var(--nv-text-secondary)]">
            {hint}
          </span>
        </div>
        <div className="flex items-end gap-2">
          <textarea
            value={value}
            disabled={disabled || running}
            rows={1}
            placeholder={placeholder}
            onChange={(event) => onChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                if (canSend) onSend();
              }
            }}
            className="max-h-36 min-h-[44px] flex-1 resize-none bg-transparent px-2 py-2 text-sm leading-6 text-[color:var(--nv-text-primary)] outline-none placeholder:text-[color:var(--nv-text-disabled)] disabled:cursor-not-allowed"
          />
          {running ? (
            <button
              type="button"
              onClick={onStop}
              className="copilot-stop-btn shrink-0"
              style={{
                color: 'var(--nv-error)',
                background: 'color-mix(in srgb, var(--nv-error) 12%, var(--nv-bg-container))',
                border: '1px solid color-mix(in srgb, var(--nv-error) 35%, var(--nv-bg-container))',
              }}
              aria-label="停止生成"
            >
              <Square size={14} color="currentColor" fill="currentColor" />
            </button>
          ) : (
            <button
              type="button"
              disabled={!canSend}
              onClick={onSend}
              className="copilot-accent-btn h-10 w-10 shrink-0 rounded-[var(--nv-radius-control)]"
              style={{
                color: 'var(--nv-primary-text)',
                background: 'var(--nv-primary)',
              }}
              aria-label="发送"
            >
              {disabled ? <LoaderCircle size={16} className="animate-spin" /> : <Send size={16} />}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
