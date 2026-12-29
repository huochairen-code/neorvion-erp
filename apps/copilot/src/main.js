import { jsx as _jsx } from "react/jsx-runtime";
import { bootstrapTheme } from '@neorvion/theme';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import './index.css';
bootstrapTheme({ mode: 'auto', appName: 'copilot' });
let root = null;
function mount() { const el = document.getElementById('root'); if (!el)
    throw new Error('未找到 #root'); root ??= createRoot(el); root.render(_jsx(StrictMode, { children: _jsx(App, {}) })); }
function unmount() { root?.unmount(); root = null; }
if (window.__POWERED_BY_WUJIE__) {
    window.__WUJIE_MOUNT = mount;
    window.__WUJIE_UNMOUNT = unmount;
    window.__WUJIE?.mount();
}
else
    mount();
