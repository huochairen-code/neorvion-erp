import { useMutation, useQuery } from '@tanstack/react-query';
import { Alert, App, Button, Card, Form, Input, InputNumber, Select, Space, Switch } from 'antd';
import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  createExperiment,
  createPromptVersion,
  getEvalTargets,
  getExperimentCatalog,
  getPromptVersions,
} from '@/api/platform';
import { useFilterStore } from '@/stores/filter-store';

type VariantForm = {
  role: string;
  name: string;
  model?: string;
  provider?: string;
  temperature?: number;
  max_tokens?: number;
  prompt_version_id?: number;
  prompt_content?: string;
  strategy?: string;
  top_k?: number;
  rerank?: boolean;
  candidate_k?: number;
  context_budget_chars?: number;
};

export function ExperimentCreatePage() {
  const { message } = App.useApp();
  const navigate = useNavigate();
  const tenantId = useFilterStore((s) => s.tenantId);
  const [form] = Form.useForm();
  const [kindHint, setKindHint] = useState<string>();
  const targets = useQuery({ queryKey: ['eval-targets', tenantId], queryFn: getEvalTargets });
  const catalog = useQuery({ queryKey: ['experiment-catalog'], queryFn: getExperimentCatalog });
  const prompts = useQuery({ queryKey: ['prompt-versions', tenantId], queryFn: () => getPromptVersions() });
  const createPrompt = useMutation({
    mutationFn: createPromptVersion,
    onSuccess: () => message.success('已保存 Prompt 版本，不会自动发布到生产'),
    onError: (error: Error) => message.error(error.message),
  });
  const create = useMutation({
    mutationFn: createExperiment,
    onSuccess: (row) => {
      message.success(row.combo_warning ? '已创建。组合变量实验结果无法直接证明某一项配置独立产生了改善。' : '已创建实验');
      navigate(`/eval/experiments/${row.id}`);
    },
    onError: (error: Error) => message.error(error.message),
  });
  const unsupported = ((catalog.data?.rag as Record<string, unknown> | undefined)?.unsupported || {}) as Record<string, string>;
  const targetId = Form.useWatch('target_id', form);
  const selected = useMemo(
    () => (targets.data ?? []).find((item) => item.id === targetId),
    [targets.data, targetId],
  );

  return (
    <section className="nv-page">
      <header className="nv-page-header">
        <div>
          <h1>创建实验</h1>
          <p>模型 / Prompt 实验必须 LIVE 或 E2E。REPLAY 只重评历史证据，不能证明新配置真实生效。</p>
        </div>
      </header>
      <Alert
        type="warning"
        showIcon
        message="模型 / Prompt 实验必须 LIVE 或 E2E。REPLAY 只重评历史证据，不能证明新配置真实生效。实验结果不会自动变更生产配置。"
      />
      <Card title="实验配置" className="nv-page-section">
        <Form
          form={form}
          layout="vertical"
          className="nv-form-stack"
          initialValues={{
            execution_kind: 'LIVE',
            coverage_scope: 'SOURCE',
            repeat_count: 1,
            variants: [
              { role: 'BASELINE', name: 'Baseline' },
              { role: 'VARIANT', name: 'Variant A' },
            ],
          }}
          onFinish={(values) => {
            const variants = (values.variants as VariantForm[]).map((item) => ({
              role: item.role,
              name: item.name,
              model: {
                provider: item.provider,
                model: item.model,
                temperature: item.temperature,
                max_tokens: item.max_tokens,
              },
              prompt: {
                prompt_version_id: item.prompt_version_id,
                prompt_content: item.prompt_content,
                prompt_purpose: selected?.source_service === 'knowledge' ? 'RAG_GENERATION' : 'AGENT_ANSWER',
              },
              rag: {
                strategy: item.strategy,
                top_k: item.top_k,
                candidate_k: item.candidate_k,
                rerank: item.rerank,
                context_budget_chars: item.context_budget_chars,
              },
            }));
            create.mutate({
              target_id: values.target_id,
              name: values.name,
              purpose: values.purpose,
              hypothesis: values.hypothesis,
              execution_kind: values.execution_kind,
              coverage_scope: values.coverage_scope,
              enable_judge: values.enable_judge,
              source_dataset_version: values.source_dataset_version,
              repeat_count: values.repeat_count,
              max_samples: values.max_samples,
              token_budget: values.token_budget,
              cost_budget: values.cost_budget,
              variants,
            });
          }}
        >
          <Form.Item name="name" label="实验名称" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="purpose" label="目的">
            <Input.TextArea rows={2} />
          </Form.Item>
          <Form.Item name="hypothesis" label="假设">
            <Input.TextArea rows={2} />
          </Form.Item>
          <Form.Item name="target_id" label="被测系统 / 冻结数据集" rules={[{ required: true }]}>
            <Select
              options={(targets.data ?? []).map((item) => ({
                value: item.id,
                label: `${item.source_service} · ${item.display_name}（数据集 ${item.source_dataset_id} / v${item.current_version ?? '-'}）`,
              }))}
            />
          </Form.Item>
          <Space wrap>
            <Form.Item name="execution_kind" label="执行模式">
              <Select
                style={{ width: 220 }}
                options={[
                  { label: 'LIVE 真实调用', value: 'LIVE' },
                  { label: 'E2E 完整链路', value: 'END_TO_END' },
                  { label: 'REPLAY 仅 RAG 检索可选用', value: 'REPLAY' },
                ]}
              />
            </Form.Item>
            <Form.Item name="coverage_scope" label="覆盖范围">
              <Select
                style={{ width: 180 }}
                options={[
                  { label: 'SOURCE', value: 'SOURCE' },
                  { label: 'E2E', value: 'E2E' },
                ]}
              />
            </Form.Item>
            <Form.Item name="repeat_count" label="重复次数">
              <InputNumber min={1} max={3} />
            </Form.Item>
            <Form.Item name="max_samples" label="最大样本">
              <InputNumber min={1} max={200} />
            </Form.Item>
            <Form.Item name="token_budget" label="Token 预算">
              <InputNumber min={1} />
            </Form.Item>
            <Form.Item name="enable_judge" label="LLM 裁判" valuePropName="checked">
              <Switch />
            </Form.Item>
          </Space>
          {selected?.source_service === 'knowledge' ? (
            <Alert
              className="mb-4"
              type="warning"
              showIcon
              message={`暂不支持：${Object.entries(unsupported)
                .map(([key, reason]) => `${key}（${reason}）`)
                .join('；')}`}
            />
          ) : null}
          {kindHint ? <Alert className="mb-4" type="info" showIcon message={kindHint} /> : null}
          <Form.List name="variants">
            {(fields, { add, remove }) => (
              <div className="space-y-3">
                {fields.map((field, index) => (
                  <Card
                    key={field.key}
                    size="small"
                    title={index === 0 ? 'Baseline 基准方案' : `Variant ${index}`}
                    extra={
                      index > 1 ? (
                        <Button danger type="link" onClick={() => remove(field.name)}>
                          删除
                        </Button>
                      ) : null
                    }
                  >
                    <Form.Item name={[field.name, 'role']} hidden initialValue={index === 0 ? 'BASELINE' : 'VARIANT'}>
                      <Input />
                    </Form.Item>
                    <Form.Item name={[field.name, 'name']} label="方案名称" rules={[{ required: true }]}>
                      <Input />
                    </Form.Item>
                    {selected?.source_service === 'copilot' ? (
                      <Space wrap>
                        <Form.Item name={[field.name, 'provider']} label="Provider">
                          <Input placeholder="openai_compat" />
                        </Form.Item>
                        <Form.Item name={[field.name, 'model']} label="Model">
                          <Input placeholder="与源服务兼容端点一致" />
                        </Form.Item>
                        <Form.Item name={[field.name, 'temperature']} label="Temperature">
                          <InputNumber min={0} max={2} step={0.1} />
                        </Form.Item>
                        <Form.Item name={[field.name, 'max_tokens']} label="Max Tokens">
                          <InputNumber min={1} max={8192} />
                        </Form.Item>
                      </Space>
                    ) : (
                      <Space wrap>
                        <Form.Item name={[field.name, 'strategy']} label="检索策略">
                          <Select
                            allowClear
                            style={{ width: 160 }}
                            options={['VECTOR', 'KEYWORD', 'HYBRID'].map((item) => ({ value: item, label: item }))}
                          />
                        </Form.Item>
                        <Form.Item name={[field.name, 'top_k']} label="Top-K">
                          <InputNumber min={1} max={50} />
                        </Form.Item>
                        <Form.Item name={[field.name, 'candidate_k']} label="Candidate K">
                          <InputNumber min={1} max={100} />
                        </Form.Item>
                        <Form.Item name={[field.name, 'rerank']} label="Rerank" valuePropName="checked">
                          <Switch />
                        </Form.Item>
                        <Form.Item name={[field.name, 'context_budget_chars']} label="Context 字符预算">
                          <InputNumber min={500} max={20000} />
                        </Form.Item>
                        <Form.Item name={[field.name, 'model']} label="生成模型">
                          <Input placeholder="可选，覆盖 Knowledge chat_model" />
                        </Form.Item>
                      </Space>
                    )}
                    <Form.Item name={[field.name, 'prompt_version_id']} label="Prompt 版本">
                      <Select
                        allowClear
                        options={(prompts.data ?? [])
                          .filter((item) =>
                            selected?.source_service === 'knowledge'
                              ? item.purpose === 'RAG_GENERATION'
                              : item.purpose === 'AGENT_ANSWER',
                          )
                          .map((item) => ({
                            value: item.id,
                            label: `${item.name} ${item.version}`,
                          }))}
                      />
                    </Form.Item>
                    <Form.Item name={[field.name, 'prompt_content']} label="或直接填写 Prompt 内容">
                      <Input.TextArea rows={4} placeholder="保存后会计算内容哈希。不会绕过 ToolPolicy / IAM。" />
                    </Form.Item>
                  </Card>
                ))}
                <Button onClick={() => add({ role: 'VARIANT', name: `Variant ${fields.length}` })}>添加 Variant</Button>
              </div>
            )}
          </Form.List>
          <div className="nv-actions">
            <Button type="primary" htmlType="submit" loading={create.isPending}>
              保存为草稿
            </Button>
            <Button
              onClick={() => {
                const values = form.getFieldsValue();
                const baseline = values.variants?.[0] || {};
                const changed = (values.variants || []).slice(1).some((item: VariantForm) => {
                  const dims = [
                    item.model !== baseline.model,
                    item.prompt_content !== baseline.prompt_content,
                    item.prompt_version_id !== baseline.prompt_version_id,
                    item.strategy !== baseline.strategy,
                    item.top_k !== baseline.top_k,
                    item.rerank !== baseline.rerank,
                  ].filter(Boolean).length;
                  return dims > 1;
                });
                setKindHint(
                  changed
                    ? '当前是组合变量实验：实验结果无法直接证明某一项配置独立产生了改善。'
                    : '当前看起来是单变量实验。',
                );
              }}
            >
              检查变量
            </Button>
          </div>
        </Form>
      </Card>
      <Card title="新建 Prompt 版本（不会发布到生产）" className="nv-page-section">
        <Form
          layout="inline"
          className="nv-filter-bar"
          onFinish={(values) =>
            createPrompt.mutate({
              purpose: selected?.source_service === 'knowledge' ? 'RAG_GENERATION' : 'AGENT_ANSWER',
              name: values.name,
              version: values.version,
              content: values.content,
            })
          }
        >
          <Form.Item name="name" rules={[{ required: true }]}>
            <Input placeholder="名称" />
          </Form.Item>
          <Form.Item name="version" rules={[{ required: true }]}>
            <Input placeholder="版本号" />
          </Form.Item>
          <Form.Item name="content" rules={[{ required: true }]}>
            <Input.TextArea placeholder="Prompt 正文" style={{ width: 360 }} />
          </Form.Item>
          <Form.Item>
          <Button htmlType="submit" loading={createPrompt.isPending}>
            保存版本
          </Button>
          </Form.Item>
        </Form>
      </Card>
    </section>
  );
}
