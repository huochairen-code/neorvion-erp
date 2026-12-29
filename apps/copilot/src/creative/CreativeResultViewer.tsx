import type { ReactNode } from 'react';
import { MaterialThumbnail } from '@/creative/MaterialThumbnail';

interface CreativeResultViewerProps {
  materialId: number;
  alt: string;
  caption?: ReactNode;
  actions?: ReactNode;
  fit?: 'contain' | 'cover';
  onOpen?: (id: number) => void;
}

export function CreativeResultViewer({
  materialId,
  alt,
  caption,
  actions,
  fit = 'contain',
  onOpen,
}: CreativeResultViewerProps) {
  return (
    <article className="cw-result">
      <MaterialThumbnail id={materialId} alt={alt} kind="preview" fit={fit} onOpen={onOpen} />
      {caption ? <div className="cw-result-caption">{caption}</div> : null}
      {actions ? <div className="cw-result-actions">{actions}</div> : null}
    </article>
  );
}
