import { create } from 'zustand';
import { shellProps } from './runtime';
export const useCopilotStore = create((set, get) => ({
    tenantId: shellProps().tenantId,
    epoch: 0,
    controller: null,
    selectedId: null,
    sidebarCollapsed: false,
    setController: (controller) => set({ controller }),
    setSelectedId: (selectedId) => set({ selectedId }),
    setSidebarCollapsed: (value) => set({ sidebarCollapsed: typeof value === 'function' ? value(get().sidebarCollapsed) : value }),
    switchTenant: (tenantId) => {
        get().controller?.abort();
        set((s) => ({ tenantId, epoch: s.epoch + 1, controller: null, selectedId: null }));
    },
    reset: () => {
        get().controller?.abort();
        set((s) => ({ epoch: s.epoch + 1, controller: null, selectedId: null }));
    },
}));
