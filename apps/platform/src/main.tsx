import { bootstrapTheme } from '@neorvion/theme';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import './index.css';

bootstrapTheme({ mode: 'auto', appName: 'platform' });
const el = document.getElementById('root');
if (!el) throw new Error('未找到 #root');
createRoot(el).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
