import axios from 'axios';
import { installCopilotAuth } from './client';
const erpApi = axios.create({
    baseURL: import.meta.env.VITE_ERP_API_BASE_URL || (import.meta.env.PROD ? '' : 'http://localhost:8011'),
    timeout: 8000,
});
installCopilotAuth(erpApi);
export async function listErpOptions(kind, q, signal) {
    const path = kind === 'supplier' ? '/api/v1/suppliers' : kind === 'customer' ? '/api/v1/customers' : kind === 'warehouse' ? '/api/v1/warehouses' : '/api/v1/product-skus';
    const response = await erpApi.get(path, {
        signal, params: { q: q || undefined, status: kind === 'sku' ? undefined : 'ACTIVE', page: 1, page_size: 20 },
    });
    if (response.data.code !== 0)
        throw new Error(response.data.message);
    return response.data.data.items.map((item) => ({
        value: Number(item.id),
        label: kind === 'sku'
            ? `${String(item.sku_code ?? '')} / ${String(item.product_name ?? '')} / ${String(item.name ?? '')}`
            : `${String(item.name ?? '')}${item.code ? ` (${String(item.code)})` : ''}`,
    }));
}
