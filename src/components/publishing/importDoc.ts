// Nhập nội dung từ Word (.docx) / Markdown (.md) / văn bản thường (.txt) thành HTML thô.
// HTML trả về CHƯA an toàn: luôn đưa qua bộ lọc máy chủ (siteArticleService.sanitize) trước khi nạp vào editor.

const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

function inlineMd(s: string): string {
  let t = esc(s);
  t = t.replace(/!\[([^\]]*)\]\((https?:[^)\s]+)\)/g, '<img src="$2" alt="$1">');
  t = t.replace(/\[([^\]]+)\]\(((?:https?:|mailto:)[^)\s]+)\)/g, '<a href="$2">$1</a>');
  t = t.replace(/`([^`]+)`/g, '<code>$1</code>');
  t = t.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>').replace(/__([^_]+)__/g, '<strong>$1</strong>');
  t = t.replace(/(^|[^*])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>');
  return t;
}

export function markdownToHtml(src: string): string {
  const lines = src.replace(/\r\n?/g, '\n').split('\n');
  const out: string[] = [];
  let list: 'ul' | 'ol' | null = null;
  let para: string[] = [];
  const flushPara = () => { if (para.length) { out.push(`<p>${inlineMd(para.join(' '))}</p>`); para = []; } };
  const closeList = () => { if (list) { out.push(`</${list}>`); list = null; } };
  for (const raw of lines) {
    const line = raw.trimEnd();
    let m: RegExpMatchArray | null;
    if (!line.trim()) { flushPara(); closeList(); continue; }
    if ((m = line.match(/^(#{1,4})\s+(.*)$/))) { flushPara(); closeList(); const n = Math.min(m[1].length + 1, 4); out.push(`<h${n}>${inlineMd(m[2])}</h${n}>`); continue; }
    if (/^(-{3,}|\*{3,})$/.test(line.trim())) { flushPara(); closeList(); out.push('<hr>'); continue; }
    if ((m = line.match(/^>\s?(.*)$/))) { flushPara(); closeList(); out.push(`<blockquote><p>${inlineMd(m[1])}</p></blockquote>`); continue; }
    if ((m = line.match(/^\s*[-*+]\s+(.*)$/))) { flushPara(); if (list !== 'ul') { closeList(); out.push('<ul>'); list = 'ul'; } out.push(`<li>${inlineMd(m[1])}</li>`); continue; }
    if ((m = line.match(/^\s*\d+[.)]\s+(.*)$/))) { flushPara(); if (list !== 'ol') { closeList(); out.push('<ol>'); list = 'ol'; } out.push(`<li>${inlineMd(m[1])}</li>`); continue; }
    closeList(); para.push(line.trim());
  }
  flushPara(); closeList();
  return out.join('\n');
}

export function textToHtml(src: string): string {
  return src.replace(/\r\n?/g, '\n').split(/\n{2,}/).map(p => p.trim()).filter(Boolean)
    .map(p => `<p>${esc(p).replace(/\n/g, '<br>')}</p>`).join('\n');
}

export const IMPORT_MAX_BYTES = 15 * 1024 * 1024;

export async function importDocumentToHtml(file: File): Promise<{ html: string; warnings: string[] }> {
  if (file.size > IMPORT_MAX_BYTES) throw new Error('Tệp quá lớn (tối đa 15MB).');
  const name = file.name.toLowerCase();
  if (name.endsWith('.docx')) {
    const mammoth = await import('mammoth/mammoth.browser');
    const res = await mammoth.convertToHtml({ arrayBuffer: await file.arrayBuffer() }, {
      convertImage: mammoth.images.imgElement(async (img: any) => {
        const b64 = await img.read('base64');
        return { src: `data:${img.contentType};base64,${b64}` };
      }),
    });
    return { html: res.value, warnings: (res.messages || []).map((m: any) => m.message).slice(0, 5) };
  }
  if (name.endsWith('.doc')) throw new Error('Chưa đọc được .doc cũ. Hãy mở bằng Word, lưu thành .docx rồi nhập lại.');
  const text = await file.text();
  if (name.endsWith('.md') || name.endsWith('.markdown')) return { html: markdownToHtml(text), warnings: [] };
  if (name.endsWith('.txt')) return { html: textToHtml(text), warnings: [] };
  throw new Error('Chỉ nhập được .docx, .md hoặc .txt.');
}
