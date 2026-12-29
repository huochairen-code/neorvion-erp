import { useQuery } from '@tanstack/react-query';
import { Empty, Modal } from 'antd';
import { listMaterials } from '@/api/materials';
import { MaterialThumbnail } from '@/creative/MaterialThumbnail';
import { useCopilotStore } from '@/store';

interface MaterialPickerProps {
  open: boolean;
  onClose: () => void;
  onPick: (id: number) => void;
  disabledIds?: number[];
}

export function MaterialPicker({ open, onClose, onPick, disabledIds = [] }: MaterialPickerProps) {
  const tenantId = useCopilotStore((s) => s.tenantId);
  const picker = useQuery({
    queryKey: ['tenant', tenantId, 'creative-material-picker'],
    queryFn: ({ signal }) => listMaterials(signal, { page: 1, page_size: 24 }),
    enabled: open && tenantId != null,
  });
  const items = picker.data?.items ?? [];

  return (
    <Modal
      title="选择素材"
      open={open}
      onCancel={onClose}
      footer={null}
      width={720}
      destroyOnHidden
    >
      {items.length === 0 ? (
        <Empty description="素材库为空" />
      ) : (
        <div className="cw-picker">
          {items.map((item) => {
            const disabled = disabledIds.includes(item.id);
            return (
              <button
                key={item.id}
                type="button"
                className="cw-picker-item"
                disabled={disabled}
                onClick={() => {
                  if (disabled) return;
                  onPick(item.id);
                  onClose();
                }}
              >
                <MaterialThumbnail id={item.id} alt={item.name} />
                <span>{item.name}</span>
              </button>
            );
          })}
        </div>
      )}
    </Modal>
  );
}
