import { ImagePlay, PenLine } from 'lucide-react';
import { BrandMark } from '@/components/BrandMark';

const COPY = {
  ads: {
    icon: ImagePlay,
    title: 'AI 广告创作',
    subtitle: '广告图片生成与广告文案生成即将在此聚合上线。',
    items: ['根据商品与卖点生成广告图', '产出可用于投放的广告文案', '生成结果将写入同一套素材库'],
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
