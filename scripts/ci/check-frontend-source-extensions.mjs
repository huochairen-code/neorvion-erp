#!/usr/bin/env node
/**
 * 前端源码扩展名门禁。
 * 业务源码必须是 TS/TSX；禁止 src 内出现编译产物 JS/JSX，也禁止与 TS 同名的 JS 重复文件。
 * 合法工具配置（eslint.config.js 等）不在 src 内，予以放行。
 */
import { existsSync, readdirSync, statSync } from 'node:fs';
import { dirname, extname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '../..');
const TARGETS = [
  'apps/shell',
  'apps/erp',
  'apps/iam',
  'apps/knowledge',
  'apps/copilot',
  'apps/platform',
  'packages/shared',
  'packages/theme',
];
const SKIP_DIRS = new Set(['node_modules', 'dist', '.tmp', 'coverage']);
const ALLOWED_ROOT_JS = new Set(['eslint.config.js']);

const problems = [];

function walk(dir, acc) {
  if (!existsSync(dir)) return;
  for (const name of readdirSync(dir)) {
    if (SKIP_DIRS.has(name)) continue;
    const full = join(dir, name);
    const stat = statSync(full);
    if (stat.isDirectory()) walk(full, acc);
    else acc.push(full);
  }
}

for (const target of TARGETS) {
  const base = join(ROOT, target);
  const files = [];
  walk(base, files);
  const srcRoot = join(base, 'src');
  for (const file of files) {
    const ext = extname(file);
    const rel = relative(ROOT, file).replaceAll('\\', '/');
    const name = file.split(/[/\\]/).pop() ?? '';
    const inSrc = file.startsWith(srcRoot + '\\') || file.startsWith(srcRoot + '/');
    if (inSrc && (ext === '.js' || ext === '.jsx')) {
      problems.push(`${rel}: src 内出现 JS/JSX 业务文件或编译产物`);
      continue;
    }
    if ((ext === '.js' || ext === '.jsx') && !ALLOWED_ROOT_JS.has(name) && !inSrc) {
      const ts = file.replace(/\.jsx?$/, '.ts');
      const tsx = file.replace(/\.jsx?$/, '.tsx');
      if (existsSync(ts) || existsSync(tsx)) {
        problems.push(`${rel}: 与 ${existsSync(tsx) ? 'TSX' : 'TS'} 同名的重复 JS，疑似 tsc 编译产物`);
      }
    }
  }
}

if (problems.length) {
  console.error(`前端源码扩展名检查失败（${problems.length}）:\n${problems.map((item) => `- ${item}`).join('\n')}`);
  process.exit(1);
}

console.log('前端源码扩展名检查通过：src 内无 JS/JSX，无 TS/JS 同名重复文件。');
