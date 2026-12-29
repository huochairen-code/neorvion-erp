import { Button, Form, Input, InputNumber, Modal, Select } from 'antd';
import { useState } from 'react';
import type { WorkflowType } from '@/types';

interface WorkflowInputFormProps {
  open: boolean;
  onClose: () => void;
  onSubmit: (
    type: WorkflowType,
    input: Record<string, unknown>,
    conversationId?: number,
  ) => Promise<void>;
}

interface WorkflowFormValues {
  workflow_type: WorkflowType;
  sku_code?: string;
  days?: number;
  warehouse_id?: number;
  conversation_id?: number;
  order_id?: number;
  knowledge_base_id?: number;
}

const WORKFLOW_OPTIONS = [
  { value: 'INVENTORY_REPLENISHMENT_WORKFLOW', label: '智能采购分析' },
  { value: 'SALES_ORDER_REVIEW_WORKFLOW', label: '销售订单只读审查' },
];

export function WorkflowInputForm({ open, onClose, onSubmit }: WorkflowInputFormProps) {
  const [form] = Form.useForm<WorkflowFormValues>();
  const [busy, setBusy] = useState(false);
  const type = Form.useWatch('workflow_type', form);

  const handleFinish = async (values: WorkflowFormValues) => {
    setBusy(true);
    try {
      const knowledgeIds = values.knowledge_base_id ? [values.knowledge_base_id] : [];
      const input =
        values.workflow_type === 'INVENTORY_REPLENISHMENT_WORKFLOW'
          ? {
              sku_code: values.sku_code,
              days: values.days,
              warehouse_id: values.warehouse_id,
              knowledge_base_ids: knowledgeIds,
            }
          : {
              order_id: values.order_id,
              knowledge_base_ids: knowledgeIds,
            };
      await onSubmit(values.workflow_type, input, values.conversation_id);
      form.resetFields();
      onClose();
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} title="创建业务工作流" footer={null} onCancel={onClose} destroyOnHidden>
      <Form
        form={form}
        layout="vertical"
        initialValues={{ workflow_type: 'INVENTORY_REPLENISHMENT_WORKFLOW', days: 30 }}
        onFinish={handleFinish}
      >
        <Form.Item name="workflow_type" label="工作流" rules={[{ required: true }]}>
          <Select options={WORKFLOW_OPTIONS} />
        </Form.Item>
        {type === 'SALES_ORDER_REVIEW_WORKFLOW' ? (
          <Form.Item name="order_id" label="销售订单 ID" rules={[{ required: true }]}>
            <InputNumber min={1} className="w-full" />
          </Form.Item>
        ) : (
          <>
            <Form.Item name="sku_code" label="SKU 编码" rules={[{ required: true }]}>
              <Input />
            </Form.Item>
            <Form.Item name="days" label="销量区间（天）">
              <InputNumber min={1} max={365} className="w-full" />
            </Form.Item>
            <Form.Item name="warehouse_id" label="分析仓库 ID（可选）">
              <InputNumber min={1} className="w-full" />
            </Form.Item>
            <Form.Item name="conversation_id" label="关联会话 ID（生成采购草稿时必需）">
              <InputNumber min={1} className="w-full" />
            </Form.Item>
          </>
        )}
        <Form.Item name="knowledge_base_id" label="Knowledge Base ID（可选）">
          <InputNumber min={1} className="w-full" />
        </Form.Item>
        <Button htmlType="submit" type="primary" loading={busy}>
          创建并分析
        </Button>
      </Form>
    </Modal>
  );
}
