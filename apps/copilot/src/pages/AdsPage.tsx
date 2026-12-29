import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button, Drawer, Empty, Input, Modal, Select, message } from 'antd';
import { Copy, Download, ImagePlay, Plus } from 'lucide-react';
import { MaterialPicker } from '@/creative/MaterialPicker';
import { MaterialThumbnail } from '@/creative/MaterialThumbnail';
import { ADS_STATUS_LABEL } from '@/creative/status';
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  TERMINAL_ADS,
  confirmAdvertisingImages,
  createAdvertisingProject,
  exportAdvertisingProject,
  fetchAdvertisingOptions,
  generateAdvertisingPlan,
  getAdvertisingProduct,
  getAdvertisingProject,
  listAdvertisingProjects,
  patchAdvertisingPlan,
  retryAdvertisingImages,
  searchAdvertisingProducts,
  type AdvertisingProject,
} from '@/api/advertising';
import { TERMINAL_CREATIVE } from '@/api/creative';
import { downloadMaterialFile } from '@/api/materials';
import { getCurrentIdentity } from '@/api/proposals';
import { useCopilotStore } from '@/store';

function copyText(value: string) {
  void navigator.clipboard.writeText(value);
  message.success('已复制');
}

export default function AdsPage() {
  const tenantId = useCopilotStore((s) => s.tenantId);
  const queryClient = useQueryClient();
  const identity = useQuery({
    queryKey: ['tenant', tenantId, 'copilot-current-identity'],
    queryFn: ({ signal }) => getCurrentIdentity(signal),
    enabled: tenantId != null,
  });
  const permissions = identity.data?.permissions ?? [];
  const canRead = permissions.includes('copilot:advertising:read');
  const canCreate = permissions.includes('copilot:advertising:create');
  const canUpdate = permissions.includes('copilot:advertising:update');
  const canProduct = permissions.includes('product:read');
  const canGenerate = permissions.includes('copilot:creative:generate');
  const canEdit = permissions.includes('copilot:creative:edit');
  const key = ['tenant', tenantId, 'advertising'] as const;

  const options = useQuery({
    queryKey: [...key, 'options'],
    queryFn: ({ signal }) => fetchAdvertisingOptions(signal),
    enabled: tenantId != null && canRead,
  });
  const [sourceType, setSourceType] = useState<'ERP' | 'MANUAL'>('MANUAL');
  const [productId, setProductId] = useState<number | null>(null);
  const [skuId, setSkuId] = useState<number | null>(null);
  const [productName, setProductName] = useState('');
  const [description, setDescription] = useState('');
  const [sellingPoints, setSellingPoints] = useState('');
  const [audience, setAudience] = useState('');
  const [platform, setPlatform] = useState('CUSTOM');
  const [market, setMarket] = useState('US');
  const [language, setLanguage] = useState('en');
  const [style, setStyle] = useState('lifestyle');
  const [form, setForm] = useState('product_ad');
  const [extra, setExtra] = useState('');
  const [ratio, setRatio] = useState('1:1');
  const [count, setCount] = useState(1);
  const [sourceIds, setSourceIds] = useState<number[]>([]);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [erpOpen, setErpOpen] = useState(false);
  const [erpQuery, setErpQuery] = useState('');
  const [refreshProduct, setRefreshProduct] = useState(false);
  const [worksOpen, setWorksOpen] = useState(false);
  const [step, setStep] = useState<1 | 2 | 3>(1);

  const recent = useQuery({
    queryKey: [...key, 'list'],
    queryFn: ({ signal }) => listAdvertisingProjects({ page: 1, page_size: 12 }, signal),
    enabled: tenantId != null && canRead,
  });
  const active = useQuery({
    queryKey: [...key, 'project', activeId],
    queryFn: ({ signal }) => getAdvertisingProject(activeId!, signal),
    enabled: tenantId != null && canRead && activeId != null,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      const taskStatus = query.state.data?.current_revision?.creative_task?.status;
      if (status && TERMINAL_ADS.has(status) && (!taskStatus || TERMINAL_CREATIVE.has(taskStatus)))
        return false;
      if (status === 'IMAGE_GENERATING' || (taskStatus && !TERMINAL_CREATIVE.has(taskStatus)))
        return 2500;
      return false;
    },
  });
  const erp = useQuery({
    queryKey: [...key, 'erp', erpQuery],
    queryFn: ({ signal }) =>
      searchAdvertisingProducts({ q: erpQuery, page: 1, page_size: 20 }, signal),
    enabled: erpOpen && tenantId != null && canProduct,
  });
  const productDetail = useQuery({
    queryKey: [...key, 'erp-detail', productId],
    queryFn: ({ signal }) => getAdvertisingProduct(productId!, signal),
    enabled: sourceType === 'ERP' && productId != null && canProduct,
  });

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: key });
  const apply = (project: AdvertisingProject) => {
    setActiveId(project.id);
    invalidate();
  };

  const create = useMutation({
    mutationFn: () =>
      createAdvertisingProject({
        source_type: sourceType,
        erp_product_id: sourceType === 'ERP' ? productId : null,
        erp_sku_id: sourceType === 'ERP' ? skuId : null,
        product_name: productName,
        description,
        selling_points: sellingPoints,
        audience,
        platform,
        market,
        language,
        style,
        form,
        extra_requirements: extra,
        source_material_ids: sourceIds,
        image_ratio: ratio,
        image_n: count,
      }),
    onSuccess: apply,
    onError: (error: Error) => message.error(error.message),
  });
  const plan = useMutation({
    mutationFn: (id: number) =>
      generateAdvertisingPlan(id, {
        source_material_ids: sourceIds,
        refresh_product: refreshProduct,
      }),
    onSuccess: apply,
    onError: (error: Error) => message.error(error.message),
  });
  const project = active.data;
  const revision = project?.current_revision;
  useEffect(() => {
    if (!project) return;
    setSourceType(project.source_type === 'ERP' ? 'ERP' : 'MANUAL');
    setProductId(project.erp_product_id);
    setSkuId(project.erp_sku_id);
    setProductName(String(project.product_snapshot.product_name || project.name || ''));
    setPlatform(project.platform);
    setMarket(project.market);
    setLanguage(project.language);
    setStyle(project.style);
    setForm(project.form);
    setExtra(project.extra_requirements);
  }, [project?.id]);
  const patch = useMutation({
    mutationFn: (payload: Record<string, unknown>) => patchAdvertisingPlan(activeId!, payload),
    onSuccess: apply,
    onError: (error: Error) => message.error(error.message),
  });
  const confirm = useMutation({
    mutationFn: async () => {
      const current = revision?.source_material_ids ?? [];
      const same =
        current.length === sourceIds.length &&
        current.every((id, index) => id === sourceIds[index]);
      if (!same || revision?.image_n !== count) {
        await patchAdvertisingPlan(activeId!, { source_material_ids: sourceIds, image_n: count });
      }
      return confirmAdvertisingImages(activeId!);
    },
    onSuccess: apply,
    onError: (error: Error) => message.error(error.message),
  });
  const retryImage = useMutation({
    mutationFn: () => retryAdvertisingImages(activeId!),
    onSuccess: apply,
    onError: (error: Error) => message.error(error.message),
  });
  const [draftHeadline, setDraftHeadline] = useState('');
  const [draftBody, setDraftBody] = useState('');
  const [draftCta, setDraftCta] = useState('');
  const [draftPoints, setDraftPoints] = useState('');
  const [draftPrompt, setDraftPrompt] = useState('');
  useEffect(() => {
    if (!revision?.plan) return;
    setDraftHeadline(revision.plan.headline || '');
    setDraftBody(revision.plan.primary_text || '');
    setDraftCta(revision.plan.cta || '');
    setDraftPoints((revision.plan.selling_points || []).join('\n'));
    setDraftPrompt(revision.plan.image_prompt || '');
    setSourceIds(revision.source_material_ids || []);
    setCount(revision.image_n || 1);
    if (revision.image_ratio) setRatio(revision.image_ratio);
  }, [
    revision?.id,
    revision?.plan.headline,
    revision?.plan.primary_text,
    revision?.plan.cta,
    revision?.plan.image_prompt,
  ]);
  const task = revision?.creative_task;
  const snapshot = project?.product_snapshot ?? {};
  const skuOptions = useMemo(() => {
    const fromDetail = (productDetail.data?.skus ?? []) as Array<{
      id?: number;
      sku_code?: string;
      name?: string;
    }>;
    if (fromDetail.length) return fromDetail.filter((item) => item.id);
    const skus = (snapshot.sku ? [snapshot.sku] : []) as Array<{
      id?: number;
      sku_code?: string;
      name?: string;
    }>;
    return skus.filter((item) => item.id);
  }, [productDetail.data, snapshot]);
  useEffect(() => {
    if (!productDetail.data) return;
    setProductName(productDetail.data.name);
    setDescription(productDetail.data.description || '');
    if (skuId == null && productDetail.data.skus?.[0]?.id) {
      setSkuId(productDetail.data.skus[0].id);
    }
  }, [productDetail.data, skuId]);
  const derivedStep: 1 | 2 | 3 = !project
    ? 1
    : project.status === 'COMPLETED' ||
        project.status === 'PARTIAL_SUCCESS' ||
        Boolean(task?.results.length)
      ? 3
      : revision?.plan.headline
        ? 2
        : 1;
  useEffect(() => {
    setStep(derivedStep);
    // 仅在切换作品时重置阶段，避免轮询把用户手动查看的步骤打回去。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project?.id]);
  useEffect(() => {
    setStep((current) => (derivedStep > current ? derivedStep : current));
  }, [derivedStep]);

  if (!canRead) {
    return (
      <div className="nv-page-body grid place-items-center">
        <Empty description="没有查看广告创作的权限" />
      </div>
    );
  }

  return (
    <div className="ads">
      <header className="ads-head">
        <h1 className="cw-title">
          <ImagePlay size={16} />
          广告创作
        </h1>
        <nav className="ads-steps" aria-label="创作阶段">
          {(
            [
              [1, '商品与要求'],
              [2, '广告方案'],
              [3, '图片作品'],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              className={`ads-step ${step === value ? 'is-active' : ''}`}
              onClick={() => setStep(value)}
            >
              {value} {label}
            </button>
          ))}
        </nav>
        <Button onClick={() => setWorksOpen(true)}>最近作品</Button>
      </header>
      <div className="ads-body">
        <aside className="ads-side copilot-scroll">
          <p className="cw-hint">{options.data?.note}</p>
          <label className="cw-label">商品来源</label>
          <Select
            value={sourceType}
            onChange={setSourceType}
            options={[
              { value: 'MANUAL', label: '手动输入' },
              { value: 'ERP', label: 'ERP 商品' },
            ]}
          />
          {sourceType === 'ERP' ? (
            <>
              {canProduct ? (
                <Button onClick={() => setErpOpen(true)}>
                  {productId ? `商品 #${productId}` : '选择 ERP 商品'}
                </Button>
              ) : (
                <p className="cw-hint">没有 product:read，不能读取 ERP 商品。可改用手动输入。</p>
              )}
              {skuOptions.length ? (
                <Select
                  value={skuId ?? undefined}
                  onChange={setSkuId}
                  options={skuOptions.map((item) => ({
                    value: item.id!,
                    label: item.sku_code || item.name || String(item.id),
                  }))}
                />
              ) : null}
              {productDetail.data ? (
                <p className="cw-hint">
                  {productDetail.data.brand_name || '无品牌'} ·{' '}
                  {productDetail.data.category_name || '未分类'}
                  {productDetail.data.description
                    ? ` · ${productDetail.data.description.slice(0, 80)}`
                    : ''}
                </p>
              ) : null}
              <label className="cw-label">
                <input
                  type="checkbox"
                  checked={refreshProduct}
                  onChange={(event) => setRefreshProduct(event.target.checked)}
                />
                生成方案时重新读取当前 ERP 商品资料
              </label>
            </>
          ) : (
            <>
              <label className="cw-label">商品名称</label>
              <Input value={productName} onChange={(event) => setProductName(event.target.value)} />
              <label className="cw-label">商品描述</label>
              <Input.TextArea
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                rows={3}
              />
              <label className="cw-label">卖点</label>
              <Input.TextArea
                value={sellingPoints}
                onChange={(event) => setSellingPoints(event.target.value)}
                rows={2}
              />
              <label className="cw-label">目标人群</label>
              <Input value={audience} onChange={(event) => setAudience(event.target.value)} />
            </>
          )}
          <label className="cw-label">平台预设</label>
          <Select value={platform} onChange={setPlatform} options={options.data?.platforms} />
          <label className="cw-label">市场</label>
          <Select value={market} onChange={setMarket} options={options.data?.markets} />
          <label className="cw-label">语言</label>
          <Select value={language} onChange={setLanguage} options={options.data?.languages} />
          <label className="cw-label">风格 / 形式</label>
          <Select value={style} onChange={setStyle} options={options.data?.styles} />
          <Select value={form} onChange={setForm} options={options.data?.forms} />
          <label className="cw-label">补充要求</label>
          <Input.TextArea
            value={extra}
            onChange={(event) => setExtra(event.target.value)}
            rows={2}
          />
          <label className="cw-label">参考图（可选，有图走编辑，无图走文生图）</label>
          <div className="cw-refs">
            {sourceIds.map((id) => (
              <div key={id} className="cw-ref">
                <MaterialThumbnail id={id} alt={`参考 ${id}`} fit="cover" />
                <Button
                  size="small"
                  onClick={() => setSourceIds((current) => current.filter((item) => item !== id))}
                >
                  移除
                </Button>
              </div>
            ))}
          </div>
          <Button
            icon={<Plus size={14} />}
            onClick={() => setPickerOpen(true)}
            disabled={sourceIds.length >= 4}
          >
            从素材库选择
          </Button>
          <label className="cw-label">比例 / 数量</label>
          <Select
            value={ratio}
            onChange={setRatio}
            options={[
              { value: '1:1', label: '1:1' },
              { value: '16:9', label: '16:9' },
              { value: '9:16', label: '9:16' },
              { value: '4:3', label: '4:3' },
              { value: '3:4', label: '3:4' },
            ]}
          />
          <Select
            value={count}
            onChange={setCount}
            options={[1, 2, 3, 4].map((item) => ({ value: item, label: `${item} 张` }))}
          />
          {canCreate ? (
            <Button type="primary" block loading={create.isPending} onClick={() => create.mutate()}>
              创建广告作品
            </Button>
          ) : (
            <p className="cw-hint">没有创建广告作品的权限</p>
          )}
        </aside>
        <section className="ads-main copilot-scroll">
          {!project ? (
            <Empty description="先填写商品资料并创建作品，再生成文案。确认后才会调用收费生图。" />
          ) : (
            <>
              <div className="cw-status">
                <strong>{ADS_STATUS_LABEL[project.status] ?? project.status}</strong>
                <span>{project.platform}</span>
                <span>{project.language}</span>
              </div>
              {project.status === 'PLANNING' || project.status === 'IMAGE_GENERATING' ? (
                <div className="cw-bar" aria-hidden="true" />
              ) : null}
              {project.error_message ? <p className="cw-error">{project.error_message}</p> : null}

              {step === 1 ? (
                <section className="ads-panel">
                  <h2>商品资料</h2>
                  <p className="cw-hint">
                    {String(snapshot.product_name || '未命名')} · {String(snapshot.source_type)} ·{' '}
                    {String(snapshot.brand_name || snapshot.category_name || '')}
                  </p>
                  {snapshot.description ? (
                    <p className="cw-hint">{String(snapshot.description).slice(0, 180)}</p>
                  ) : null}
                  {canCreate && !revision?.plan.headline ? (
                    <Button
                      type="primary"
                      loading={plan.isPending}
                      onClick={() => plan.mutate(project.id)}
                    >
                      生成广告方案
                    </Button>
                  ) : (
                    <Button onClick={() => setStep(2)}>查看广告方案</Button>
                  )}
                </section>
              ) : null}

              {step === 2 ? (
                <section className="ads-panel">
                  <h2>广告方案</h2>
                  {revision?.plan.headline ? (
                    <>
                      <label className="cw-label">卖点</label>
                      <Input.TextArea
                        value={draftPoints}
                        disabled={!canUpdate}
                        onChange={(event) => setDraftPoints(event.target.value)}
                        rows={3}
                      />
                      <label className="cw-label">标题</label>
                      <Input
                        value={draftHeadline}
                        disabled={!canUpdate}
                        onChange={(event) => setDraftHeadline(event.target.value)}
                      />
                      <label className="cw-label">正文</label>
                      <Input.TextArea
                        value={draftBody}
                        disabled={!canUpdate}
                        onChange={(event) => setDraftBody(event.target.value)}
                        rows={4}
                      />
                      <label className="cw-label">CTA</label>
                      <Input
                        value={draftCta}
                        disabled={!canUpdate}
                        onChange={(event) => setDraftCta(event.target.value)}
                      />
                      <label className="cw-label">图片 Prompt</label>
                      <Input.TextArea
                        value={draftPrompt}
                        disabled={!canUpdate}
                        onChange={(event) => setDraftPrompt(event.target.value)}
                        rows={3}
                      />
                      {canUpdate ? (
                        <Button
                          loading={patch.isPending}
                          onClick={() =>
                            patch.mutate({
                              headline: draftHeadline,
                              primary_text: draftBody,
                              cta: draftCta,
                              image_prompt: draftPrompt,
                              selling_points: draftPoints
                                .split('\n')
                                .map((item) => item.trim())
                                .filter(Boolean),
                              source_material_ids: sourceIds,
                              image_n: count,
                            })
                          }
                        >
                          保存方案修改
                        </Button>
                      ) : null}
                      {(revision.warnings || []).map((item) => (
                        <p key={item} className="cw-hint">
                          {item}
                        </p>
                      ))}
                      <p className="cw-hint">
                        文案模型：{revision.llm_model || '未知'} · Token：
                        {revision.llm_usage?.prompt_tokens != null ||
                        revision.llm_usage?.completion_tokens != null
                          ? `${String(revision.llm_usage.prompt_tokens ?? '?')}/${String(revision.llm_usage.completion_tokens ?? '?')}`
                          : '未知'}
                        {' · '}
                        图片模型：{task?.model || '确认后才提交'} ·
                        费用：未知（无可靠计费数据时不估算）
                      </p>
                      <div className="cw-actions">
                        <Button
                          icon={<Copy size={14} />}
                          onClick={() => copyText(revision.plan.headline)}
                        >
                          复制标题
                        </Button>
                        <Button
                          icon={<Copy size={14} />}
                          onClick={() =>
                            copyText(
                              `${revision.plan.headline}\n\n${revision.plan.primary_text}\n${revision.plan.cta}`,
                            )
                          }
                        >
                          复制文案
                        </Button>
                        {canCreate ? (
                          <Button loading={plan.isPending} onClick={() => plan.mutate(project.id)}>
                            重新生成文案
                          </Button>
                        ) : null}
                        {canCreate ? (
                          <Button
                            type="primary"
                            loading={confirm.isPending}
                            disabled={
                              Boolean(revision.creative_task_id) ||
                              (!canGenerate && sourceIds.length === 0) ||
                              (!canEdit && sourceIds.length > 0)
                            }
                            onClick={() => confirm.mutate()}
                          >
                            确认并生成 {revision.image_n} 张图片
                          </Button>
                        ) : null}
                      </div>
                    </>
                  ) : canCreate ? (
                    <Button
                      type="primary"
                      loading={plan.isPending}
                      onClick={() => plan.mutate(project.id)}
                    >
                      生成广告方案
                    </Button>
                  ) : (
                    <Empty description="尚未生成方案" />
                  )}
                </section>
              ) : null}

              {step === 3 ? (
                <section className="ads-panel">
                  <h2>图片作品</h2>
                  {task?.results.length ? (
                    <>
                      <article className="cw-result">
                        <div className="cw-result-actions">
                          <strong>{revision?.plan.headline}</strong>
                          <p>{revision?.plan.primary_text}</p>
                          <p>{revision?.plan.cta}</p>
                          <p className="cw-hint">此为文案与图片组合预览，原始图片并未嵌入文字。</p>
                        </div>
                      </article>
                      <div className="cw-results">
                        {task.results.map((item) => (
                          <article key={item.material_id} className="cw-result">
                            <MaterialThumbnail id={item.material_id} alt={item.name || '广告图'} />
                            <div className="cw-result-actions">
                              <Button
                                size="small"
                                icon={<Download size={12} />}
                                onClick={() =>
                                  void downloadMaterialFile(
                                    item.material_id,
                                    `${item.name || 'ad'}.png`,
                                  )
                                }
                              >
                                下载
                              </Button>
                              <Link to="/materials">查看素材</Link>
                              <Link to={`/image-editing?materialIds=${item.material_id}&from=ads`}>
                                继续编辑
                              </Link>
                            </div>
                          </article>
                        ))}
                      </div>
                    </>
                  ) : (
                    <Empty description="确认方案后才会生成图片" />
                  )}
                  {revision?.creative_task_id && task?.status === 'FAILED' && canCreate ? (
                    <Button loading={retryImage.isPending} onClick={() => retryImage.mutate()}>
                      仅重试图片
                    </Button>
                  ) : null}
                  <div className="cw-actions">
                    <Button
                      icon={<Download size={14} />}
                      onClick={() => void exportAdvertisingProject(project.id)}
                    >
                      导出文案和图片
                    </Button>
                  </div>
                </section>
              ) : null}
            </>
          )}
        </section>
      </div>
      <Drawer title="最近作品" open={worksOpen} onClose={() => setWorksOpen(false)} width={360}>
        {(recent.data?.items ?? []).length === 0 ? (
          <Empty description="暂无广告作品" />
        ) : (
          recent.data?.items.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`cw-history-item ${activeId === item.id ? 'is-active' : ''}`}
              onClick={() => {
                setActiveId(item.id);
                setWorksOpen(false);
              }}
            >
              <div>
                <div className="cw-history-prompt">{item.name}</div>
                <div className="cw-history-meta">
                  {ADS_STATUS_LABEL[item.status]} · {new Date(item.created_at).toLocaleString()}
                </div>
              </div>
            </button>
          ))
        )}
        {project?.revisions.length ? (
          <>
            <div className="cw-title">版本</div>
            {project.revisions.map((item) => (
              <div key={item.id} className="cw-history-item">
                <div>
                  <div className="cw-history-prompt">
                    r{item.revision_index} {item.plan.headline || '未命名方案'}
                  </div>
                  <div className="cw-history-meta">
                    {item.creative_task_id ? `任务 ${item.creative_task_id}` : '未生图'} ·{' '}
                    {item.plan_source}
                  </div>
                </div>
              </div>
            ))}
          </>
        ) : null}
      </Drawer>
      <MaterialPicker
        open={pickerOpen}
        onClose={() => setPickerOpen(false)}
        disabledIds={sourceIds}
        onPick={(id) =>
          setSourceIds((current) =>
            current.includes(id) || current.length >= 4 ? current : [...current, id],
          )
        }
      />
      <Modal
        title="选择 ERP 商品"
        open={erpOpen}
        onCancel={() => setErpOpen(false)}
        footer={null}
        width={640}
      >
        <Input.Search
          value={erpQuery}
          onChange={(event) => setErpQuery(event.target.value)}
          placeholder="搜索商品名称或编码"
        />
        {(erp.data?.items ?? []).map((item) => (
          <button
            key={item.id}
            type="button"
            className="hist-row"
            onClick={() => {
              setProductId(item.id);
              setProductName(item.name);
              setErpOpen(false);
            }}
          >
            <div>
              <div>{item.name}</div>
              <div className="cw-history-meta">
                {item.code} · {item.brand_name || '无品牌'} · {item.category_name || '未分类'}
              </div>
            </div>
          </button>
        ))}
      </Modal>
    </div>
  );
}
