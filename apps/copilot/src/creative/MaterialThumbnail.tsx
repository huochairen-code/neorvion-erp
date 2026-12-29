import { useQuery } from '@tanstack/react-query';
import { fetchMaterialBlob } from '@/api/materials';
import { useObjectUrl } from '@/creative/useObjectUrl';
import { useCopilotStore } from '@/store';

interface MaterialThumbnailProps {
  id: number;
  alt: string;
  kind?: 'preview' | 'original';
  fit?: 'contain' | 'cover';
  className?: string;
  onOpen?: (id: number) => void;
}

export function MaterialThumbnail({
  id,
  alt,
  kind = 'preview',
  fit = 'contain',
  className = '',
  onOpen,
}: MaterialThumbnailProps) {
  const tenantId = useCopilotStore((s) => s.tenantId);
  const query = useQuery({
    queryKey: ['tenant', tenantId, 'material-blob', id, kind],
    queryFn: ({ signal }) => fetchMaterialBlob(id, kind, signal),
    staleTime: 5 * 60_000,
  });
  const url = useObjectUrl(query.data);
  const frameClass = `cw-thumb cw-thumb-${fit} ${className}`.trim();
  if (query.isError) return <div className={`${frameClass} is-missing`}>文件缺失</div>;
  if (!url) return <div className={`${frameClass} is-loading`}>加载中</div>;
  const image = <img src={url} alt={alt} />;
  if (!onOpen) return <div className={frameClass}>{image}</div>;
  return (
    <button
      type="button"
      className={`${frameClass} is-zoom`}
      onClick={() => onOpen(id)}
      aria-label={`查看 ${alt}`}
    >
      {image}
    </button>
  );
}
