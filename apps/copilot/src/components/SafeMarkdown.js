import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
import { memo } from 'react';
function renderInline(text) {
    const nodes = [];
    const pattern = /(\*\*[^*]+\*\*|`[^`]+`)/g;
    let last = 0;
    let match = pattern.exec(text);
    let key = 0;
    while (match) {
        if (match.index > last)
            nodes.push(text.slice(last, match.index));
        const token = match[0];
        nodes.push(token.startsWith('**') ? (_jsx("strong", { className: "font-semibold text-[color:var(--nv-text-primary)]", children: token.slice(2, -2) }, key)) : (_jsx("code", { className: "rounded-md bg-[var(--nv-bg-hover)] px-1.5 py-0.5 font-mono text-[12px] text-[color:var(--nv-text-primary)]", children: token.slice(1, -1) }, key)));
        key += 1;
        last = match.index + token.length;
        match = pattern.exec(text);
    }
    if (last < text.length)
        nodes.push(text.slice(last));
    return nodes;
}
function splitRow(row) {
    const cells = [];
    let cell = '';
    for (let index = 0; index < row.length; index += 1) {
        const char = row[index];
        const next = row[index + 1];
        if (char === '\\' && (next === '|' || next === '\\')) {
            cell += next;
            index += 1;
        }
        else if (char === '|') {
            cells.push(cell.trim());
            cell = '';
        }
        else {
            cell += char;
        }
    }
    cells.push(cell.trim());
    // 首尾竖线可省略；转义的竖线保留在单元格内。
    if (cells.length > 1 && cells[0] === '')
        cells.shift();
    if (cells.length > 1 && cells[cells.length - 1] === '')
        cells.pop();
    return cells;
}
const ATX_HEADING = /^(#{1,3})\s+(.*)$/;
/** 表头和分隔行必须列数一致，供块解析和段落边界共用。 */
function tableHeaders(line, divider) {
    if (!line.includes('|') || !divider.includes('|'))
        return null;
    const headers = splitRow(line);
    const separators = splitRow(divider);
    return headers.length === separators.length && separators.every((cell) => /^:?-+:?$/.test(cell))
        ? headers
        : null;
}
function isParagraphBreak(line) {
    return (!line.trim() ||
        line.startsWith('```') ||
        ATX_HEADING.test(line) ||
        line.startsWith('> ') ||
        /^[-*]\s+/.test(line) ||
        /^\d+\.\s+/.test(line));
}
export function parseMarkdownBlocks(text) {
    const lines = text.replace(/\r\n?/g, '\n').split('\n');
    const blocks = [];
    let index = 0;
    const limit = lines.length + 2;
    let steps = 0;
    while (index < lines.length && steps < limit) {
        steps += 1;
        const started = index;
        const line = lines[index] ?? '';
        if (line.startsWith('```')) {
            const body = [];
            index += 1;
            while (index < lines.length && !(lines[index] ?? '').startsWith('```')) {
                body.push(lines[index] ?? '');
                index += 1;
            }
            blocks.push({ type: 'code', text: body.join('\n') });
            index += 1;
            continue;
        }
        const heading = ATX_HEADING.exec(line);
        if (heading) {
            blocks.push({ type: 'heading', level: heading[1].length, text: heading[2] ?? '' });
            index += 1;
            continue;
        }
        if (line.startsWith('> ')) {
            const body = [];
            while (index < lines.length && (lines[index] ?? '').startsWith('> ')) {
                body.push((lines[index] ?? '').slice(2));
                index += 1;
            }
            blocks.push({ type: 'quote', text: body.join('\n') });
            continue;
        }
        const divider = index + 1 < lines.length ? (lines[index + 1] ?? '') : '';
        const headers = tableHeaders(line, divider);
        if (headers) {
            index += 2;
            const rows = [];
            while (index < lines.length) {
                const current = lines[index] ?? '';
                if (isParagraphBreak(current) || !current.includes('|'))
                    break;
                const cells = splitRow(current);
                rows.push(headers.map((_, column) => cells[column] ?? ''));
                index += 1;
            }
            blocks.push({ type: 'table', headers, rows });
            continue;
        }
        const ordered = /^\d+\.\s+/.test(line);
        const bullet = /^[-*]\s+/.test(line);
        if (ordered || bullet) {
            const items = [];
            const pattern = ordered ? /^\d+\.\s+/ : /^[-*]\s+/;
            while (index < lines.length && pattern.test(lines[index] ?? '')) {
                items.push((lines[index] ?? '').replace(pattern, ''));
                index += 1;
            }
            blocks.push({ type: 'list', ordered, items });
            continue;
        }
        if (!line.trim()) {
            index += 1;
            continue;
        }
        const body = [];
        while (index < lines.length) {
            const current = lines[index] ?? '';
            if (isParagraphBreak(current) || tableHeaders(current, lines[index + 1] ?? ''))
                break;
            body.push(current);
            index += 1;
        }
        if (body.length)
            blocks.push({ type: 'paragraph', text: body.join('\n') });
        if (index <= started) {
            if (line)
                blocks.push({ type: 'paragraph', text: line });
            index += 1;
        }
    }
    return blocks;
}
/** 仅构造 React 文本节点的轻量 Markdown，不解析 HTML、链接或可执行内容。 */
export const SafeMarkdown = memo(function SafeMarkdown({ text }) {
    const blocks = parseMarkdownBlocks(text);
    return (_jsx("div", { className: "space-y-3 text-[15px] leading-7 text-[color:var(--nv-text-primary)]", children: blocks.map((block, index) => {
            if (block.type === 'heading') {
                const Tag = block.level === 1 ? 'h3' : block.level === 2 ? 'h4' : 'h5';
                return (_jsx(Tag, { className: "font-semibold tracking-tight text-[color:var(--nv-text-primary)]", children: renderInline(block.text) }, index));
            }
            if (block.type === 'quote') {
                return (_jsx("blockquote", { className: "border-l-[3px] border-[color:var(--nv-primary)] bg-[var(--nv-bg-layout)] px-4 py-2 text-[color:var(--nv-text-secondary)]", children: renderInline(block.text) }, index));
            }
            if (block.type === 'code') {
                return (_jsx("pre", { className: "overflow-x-auto rounded-xl bg-[var(--nv-code-bg)] px-4 py-3 font-mono text-[12px] leading-6 text-[color:var(--nv-code-text)]", children: block.text }, index));
            }
            if (block.type === 'list') {
                const ListTag = block.ordered ? 'ol' : 'ul';
                return (_jsx(ListTag, { className: `space-y-1 pl-5 ${block.ordered ? 'list-decimal' : 'list-disc'} text-[color:var(--nv-text-primary)]`, children: block.items.map((item, itemIndex) => (_jsx("li", { children: renderInline(item) }, itemIndex))) }, index));
            }
            if (block.type === 'table') {
                return (_jsx("div", { className: "overflow-x-auto rounded-xl border border-[color:var(--nv-border)]", children: _jsxs("table", { className: "min-w-full text-left text-[13px]", children: [_jsx("thead", { className: "bg-[var(--nv-bg-layout)] text-[color:var(--nv-text-secondary)]", children: _jsx("tr", { children: block.headers.map((header, headerIndex) => (_jsx("th", { className: "px-3 py-2 font-medium", children: renderInline(header) }, headerIndex))) }) }), _jsx("tbody", { children: block.rows.map((row, rowIndex) => (_jsx("tr", { className: "border-t border-[#E2E8F0]", children: row.map((cell, cellIndex) => (_jsx("td", { className: "px-3 py-2 text-[color:var(--nv-text-primary)]", children: renderInline(cell) }, cellIndex))) }, rowIndex))) })] }) }, index));
            }
            return (_jsx("p", { className: "whitespace-pre-wrap break-words", children: renderInline(block.text) }, index));
        }) }));
});
