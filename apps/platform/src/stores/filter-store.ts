import { create } from 'zustand';

interface FilterState {
  tenantId: number | undefined;
  setTenantId: (tenantId: number | undefined) => void;
}

export const useFilterStore = create<FilterState>((set) => ({
  tenantId: undefined,
  setTenantId: (tenantId) => set({ tenantId }),
}));
