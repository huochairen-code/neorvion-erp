import { jsx as _jsx } from "react/jsx-runtime";
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { Sidebar } from './Sidebar';
function renderSidebar(pathname, permissions) {
    return renderToStaticMarkup(_jsx(QueryClientProvider, { client: new QueryClient(), children: _jsx(MemoryRouter, { initialEntries: [pathname], children: _jsx(Sidebar, { collapsed: false, narrow: false, permissions: permissions, onToggle: () => undefined }) }) }));
}
describe('Sidebar information architecture', () => {
    it('keeps chat resources local to the assistant page', () => {
        expect(renderSidebar('/chat', ['copilot:use'])).toContain('新建对话');
        expect(renderSidebar('/tasks', ['copilot:use'])).not.toContain('新建对话');
        expect(renderSidebar('/chat', ['copilot:use'])).toContain('记忆管理');
    });
    it('shows protected modules only with their catalog permissions', () => {
        const ordinary = renderSidebar('/chat', ['copilot:use']);
        expect(ordinary).not.toContain('业务洞察');
        expect(ordinary).not.toContain('AI 管理中心');
        expect(ordinary).not.toContain('素材管理');
        expect(ordinary).not.toContain('图片生成');
        expect(ordinary).not.toContain('图片编辑');
        expect(ordinary).not.toContain('广告创作');
        const administrator = renderSidebar('/manage', [
            'copilot:use',
            'copilot:insight:read',
            'copilot:evaluation:read',
            'copilot:material:read',
            'copilot:creative:read',
            'copilot:advertising:read',
        ]);
        expect(administrator).toContain('业务洞察');
        expect(administrator).toContain('AI 管理中心');
        expect(administrator).toContain('素材管理');
        expect(administrator).toContain('图片生成');
        expect(administrator).toContain('图片编辑');
        expect(administrator).toContain('广告创作');
        expect(administrator).toContain('创作历史');
    });
});
