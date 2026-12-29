import { describe, expect, it } from 'vitest';
import { useFilterStore } from './filter-store';

describe('filter-store', () => {
  it('切换租户', () => {
    useFilterStore.setState({ tenantId: 1 });
    useFilterStore.getState().setTenantId(2);
    expect(useFilterStore.getState().tenantId).toBe(2);
    useFilterStore.getState().setTenantId(undefined);
    expect(useFilterStore.getState().tenantId).toBeUndefined();
  });
});
