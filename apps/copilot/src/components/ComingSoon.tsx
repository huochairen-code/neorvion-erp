import { History, ImagePlay, PenLine, PencilRuler, Sparkles } from 'lucide-react';
import { BrandMark } from '@/components/BrandMark';

const COPY = {
  ads: {
    icon: ImagePlay,
    title: 'AI 广告创作',
    subtitle: '广告图片生成与广告文案生成即将在此聚合上线。',
    items: ['根据商品与卖点生成广告图', '产出可用于投放的广告文案', '生成结果将写入同一套素材库'],
  },
  history: {
    icon: History,
    title: '创作历史',
    subtitle: '图片与文案生成记录将集中在这里查看，不会用示例数据冒充已完成。',
    items: ['回看广告图与文案版本', '按时间和会话筛选记录', '把可用素材带回创作流程'],
  },
  imageGeneration: {
    icon: Sparkles,
    title: 'AI 图片生成',
    subtitle: '通义万相配置已接入 Copilot，本页尚未发起真实生图，不会产生费用或示例图。',
    items: ['按商品与卖点生成营销图', '生成结果保存到素材库', '后续由 Agent 工具复用同一 MaterialService'],
  },
  imageEditing: {
    icon: PencilRuler,
    title: 'AI 图片编辑',
    subtitle: '图片编辑尚未接入。编辑结果将作为新素材入库，不会覆盖原始文件。',
    items: ['基于素材库已有图片二次编辑', '新图单独保存并可被对话引用', '原始上传文件保持只读'],
  },
} as const;

export function ComingSoon({ kind }: { kind: keyof typeof COPY }) {
  const item = COPY[kind];
  const Icon = item.icon;
  return (
    <div className="nv-page-body" style={{ display: 'grid', placeItems: 'center' }}>
      <section className="nv-page" style={{ width: '100%', maxWidth: 560 }}>
        <header className="nv-page-header" style={{ justifyContent: 'center', textAlign: 'center' }}>
          <div>
            <div
              style={{
                display: 'grid',
                placeItems: 'center',
                width: 48,
                height: 48,
                margin: '0 auto 12px',
                borderRadius: 'var(--nv-radius-card)',
                background: 'var(--nv-bg-selected)',
                color: 'var(--nv-primary)',
              }}
            >
              <Icon size={22} />
            </div>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8 }}>
              <BrandMark size={28} />
              <h1>{item.title}</h1>
            </div>
            <p>{item.subtitle}</p>
          </div>
        </header>
        <div className="nv-stack">
          {item.items.map((line) => (
            <div
              key={line}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 12,
                padding: '12px 16px',
                border: '1px solid var(--nv-border)',
                borderRadius: 'var(--nv-radius-card)',
                background: 'var(--nv-bg-container)',
                color: 'var(--nv-text-primary)',
                fontSize: 13,
              }}
            >
              <PenLine size={16} className="shrink-0" style={{ color: 'var(--nv-primary)' }} />
              {line}
            </div>
          ))}
        </div>
        <p style={{ textAlign: 'center', color: 'var(--nv-text-secondary)', fontSize: 12, margin: 0 }}>
          功能正在建设中
        </p>
      </section>
    </div>
  );
}
