import { jsx as _jsx } from "react/jsx-runtime";
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import MemorySettingsPage from './MemorySettingsPage';
describe('MemorySettingsPage', () => {
    it('renders management copy without worker jargon for ordinary users', () => {
        const html = renderToStaticMarkup(_jsx(QueryClientProvider, { client: new QueryClient(), children: _jsx(MemoryRouter, { children: _jsx(MemorySettingsPage, {}) }) }));
        expect(html).toContain('记忆管理');
        expect(html).toContain('自动记忆提取');
        expect(html).toContain('跨服务共享记忆');
        expect(html).toContain('关闭自动提取或跨服务共享都不会删除已有记忆');
        expect(html).not.toContain('Lease');
        expect(html).not.toContain('Worker');
    });
});
