import React, { useEffect, useImperativeHandle, useReducer, forwardRef } from 'react';
import { useEditor, EditorContent, type Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import Link from '@tiptap/extension-link';
import Image from '@tiptap/extension-image';
import TextAlign from '@tiptap/extension-text-align';
import { TextStyle, Color } from '@tiptap/extension-text-style';
import Highlight from '@tiptap/extension-highlight';
import { Table, TableRow, TableCell, TableHeader } from '@tiptap/extension-table';
import Youtube from '@tiptap/extension-youtube';
import Placeholder from '@tiptap/extension-placeholder';
import {
  Bold, Italic, Underline as UnderlineIcon, Strikethrough, List, ListOrdered, Heading1, Heading2, Heading3, Quote,
  Link2, Image as ImageIcon, AlignLeft, AlignCenter, AlignRight, Undo2, Redo2, Table2, Minus, Highlighter,
  Youtube as YoutubeIcon, Code2, RemoveFormatting, Plus, Trash2, Palette,
} from 'lucide-react';
import { appDialog } from '../AppDialog';

export interface RichEditorHandle {
  getHtml: () => string;
  setHtml: (html: string) => void;
  insertImage: (url: string) => void;
}

interface Props {
  initialHtml: string;
  onPickImage: () => void;
  onChange?: () => void;
}

const COLORS = ['#000000', '#1e6ef3', '#dc2626', '#16a34a', '#d97706', '#7c3aed'];
const YT_RE = /^https:\/\/(www\.)?(youtube\.com\/watch\?v=|youtu\.be\/|youtube\.com\/embed\/)[A-Za-z0-9_-]{6,20}/;

const Btn = ({ on, active, title, disabled, children }: { on: () => void; active?: boolean; title: string; disabled?: boolean; children: React.ReactNode }) => (
  <button type="button" title={title} aria-label={title} disabled={disabled}
    onMouseDown={e => e.preventDefault()} onClick={on}
    className={`p-1.5 rounded-lg cursor-pointer disabled:opacity-30 ${active ? 'bg-[#0B72CE] text-white' : 'text-slate-600 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-700'}`}>
    {children}
  </button>
);
const Sep = () => <span className="w-px h-5 bg-slate-200 dark:bg-slate-600 mx-1" />;

export const RichEditor = forwardRef<RichEditorHandle, Props>(({ initialHtml, onPickImage, onChange }, ref) => {
  const editor = useEditor({
    extensions: [
      StarterKit.configure({ heading: { levels: [1, 2, 3] }, link: false }),
      Link.configure({ openOnClick: false, autolink: true, HTMLAttributes: { rel: 'noopener noreferrer', target: '_blank' } }),
      Image,
      TextAlign.configure({ types: ['heading', 'paragraph'] }),
      TextStyle, Color,
      Highlight,
      Table.configure({ resizable: false }), TableRow, TableHeader, TableCell,
      Youtube.configure({ nocookie: true, width: 560, height: 315 }),
      Placeholder.configure({ placeholder: 'Viết nội dung bài ở đây…' }),
    ],
    content: initialHtml || '',
    onUpdate: () => onChange?.(),
    editorProps: {
      attributes: {
        class: 'site-prose min-h-[320px] max-h-[65vh] overflow-y-auto p-4 text-sm leading-relaxed text-slate-800 dark:text-slate-100 bg-white dark:bg-slate-900 outline-none',
      },
    },
  });

  useImperativeHandle(ref, () => ({
    getHtml: () => (editor && !editor.isEmpty ? editor.getHTML() : ''),
    setHtml: (html: string) => { editor?.commands.setContent(html, { emitUpdate: true }); },
    insertImage: (url: string) => { editor?.chain().focus().setImage({ src: url }).run(); },
  }), [editor]);

  useEffect(() => () => { editor?.destroy(); }, [editor]);

  if (!editor) return <div className="min-h-[320px] p-4 text-xs text-slate-500">Đang tải trình soạn…</div>;
  return (
    <div className="rounded-xl border border-slate-200 dark:border-slate-700 overflow-hidden">
      <Toolbar editor={editor} onPickImage={onPickImage} />
      <EditorContent editor={editor} />
    </div>
  );
});
RichEditor.displayName = 'RichEditor';

function Toolbar({ editor, onPickImage }: { editor: Editor; onPickImage: () => void }) {
  const [, bump] = useReducer((n: number) => n + 1, 0);
  useEffect(() => {
    editor.on('transaction', bump);
    return () => { editor.off('transaction', bump); };
  }, [editor]);
  const ic = 'w-4 h-4';
  const setLink = async () => {
    const prev = editor.getAttributes('link').href as string | undefined;
    const url = await appDialog.prompt('Nhập địa chỉ liên kết (https://...). Để trống để gỡ liên kết.', { defaultValue: prev || '' });
    if (url === null || url === undefined) return;
    const u = String(url).trim();
    if (!u) { editor.chain().focus().extendMarkRange('link').unsetLink().run(); return; }
    if (!/^(https?:|mailto:|tel:)/i.test(u)) { await appDialog.alert('Liên kết phải bắt đầu bằng https://, mailto: hoặc tel:'); return; }
    editor.chain().focus().extendMarkRange('link').setLink({ href: u }).run();
  };
  const addYoutube = async () => {
    const url = await appDialog.prompt('Dán liên kết video YouTube');
    if (!url) return;
    if (!YT_RE.test(url.trim())) { await appDialog.alert('Chỉ nhận liên kết YouTube (youtube.com hoặc youtu.be).'); return; }
    editor.chain().focus().setYoutubeVideo({ src: url.trim() }).run();
  };
  const inTable = editor.isActive('table');
  return (
    <div className="flex flex-wrap items-center gap-0.5 p-1.5 border-b border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800">
      <Btn title="Hoàn tác" on={() => editor.chain().focus().undo().run()} disabled={!editor.can().undo()}><Undo2 className={ic} /></Btn>
      <Btn title="Làm lại" on={() => editor.chain().focus().redo().run()} disabled={!editor.can().redo()}><Redo2 className={ic} /></Btn>
      <Sep />
      <Btn title="Tiêu đề 1" active={editor.isActive('heading', { level: 1 })} on={() => editor.chain().focus().toggleHeading({ level: 1 }).run()}><Heading1 className={ic} /></Btn>
      <Btn title="Tiêu đề 2" active={editor.isActive('heading', { level: 2 })} on={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}><Heading2 className={ic} /></Btn>
      <Btn title="Tiêu đề 3" active={editor.isActive('heading', { level: 3 })} on={() => editor.chain().focus().toggleHeading({ level: 3 }).run()}><Heading3 className={ic} /></Btn>
      <Sep />
      <Btn title="Đậm" active={editor.isActive('bold')} on={() => editor.chain().focus().toggleBold().run()}><Bold className={ic} /></Btn>
      <Btn title="Nghiêng" active={editor.isActive('italic')} on={() => editor.chain().focus().toggleItalic().run()}><Italic className={ic} /></Btn>
      <Btn title="Gạch chân" active={editor.isActive('underline')} on={() => editor.chain().focus().toggleUnderline().run()}><UnderlineIcon className={ic} /></Btn>
      <Btn title="Gạch ngang" active={editor.isActive('strike')} on={() => editor.chain().focus().toggleStrike().run()}><Strikethrough className={ic} /></Btn>
      <Btn title="Tô nền" active={editor.isActive('highlight')} on={() => editor.chain().focus().toggleHighlight().run()}><Highlighter className={ic} /></Btn>
      <Btn title="Mã" active={editor.isActive('code')} on={() => editor.chain().focus().toggleCode().run()}><Code2 className={ic} /></Btn>
      <span className="flex items-center gap-0.5 px-1" title="Màu chữ">
        <Palette className="w-3.5 h-3.5 text-slate-500" />
        {COLORS.map(c => (
          <button key={c} type="button" aria-label={`Màu ${c}`} onMouseDown={e => e.preventDefault()}
            onClick={() => editor.chain().focus().setColor(c).run()}
            className="w-4 h-4 rounded-full border border-slate-300 cursor-pointer" style={{ background: c }} />
        ))}
      </span>
      <Sep />
      <Btn title="Căn trái" active={editor.isActive({ textAlign: 'left' })} on={() => editor.chain().focus().setTextAlign('left').run()}><AlignLeft className={ic} /></Btn>
      <Btn title="Căn giữa" active={editor.isActive({ textAlign: 'center' })} on={() => editor.chain().focus().setTextAlign('center').run()}><AlignCenter className={ic} /></Btn>
      <Btn title="Căn phải" active={editor.isActive({ textAlign: 'right' })} on={() => editor.chain().focus().setTextAlign('right').run()}><AlignRight className={ic} /></Btn>
      <Sep />
      <Btn title="Danh sách" active={editor.isActive('bulletList')} on={() => editor.chain().focus().toggleBulletList().run()}><List className={ic} /></Btn>
      <Btn title="Danh sách số" active={editor.isActive('orderedList')} on={() => editor.chain().focus().toggleOrderedList().run()}><ListOrdered className={ic} /></Btn>
      <Btn title="Trích dẫn" active={editor.isActive('blockquote')} on={() => editor.chain().focus().toggleBlockquote().run()}><Quote className={ic} /></Btn>
      <Btn title="Đường kẻ ngang" on={() => editor.chain().focus().setHorizontalRule().run()}><Minus className={ic} /></Btn>
      <Sep />
      <Btn title="Chèn liên kết" active={editor.isActive('link')} on={setLink}><Link2 className={ic} /></Btn>
      <Btn title="Chèn ảnh" on={onPickImage}><ImageIcon className={ic} /></Btn>
      <Btn title="Chèn video YouTube" on={addYoutube}><YoutubeIcon className={ic} /></Btn>
      <Btn title="Chèn bảng 3×3" on={() => editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}><Table2 className={ic} /></Btn>
      {inTable && (<>
        <Btn title="Thêm cột" on={() => editor.chain().focus().addColumnAfter().run()}><Plus className={ic} /></Btn>
        <Btn title="Thêm hàng" on={() => editor.chain().focus().addRowAfter().run()}><List className={ic} /></Btn>
        <Btn title="Xoá bảng" on={() => editor.chain().focus().deleteTable().run()}><Trash2 className={ic} /></Btn>
      </>)}
      <Sep />
      <Btn title="Xoá định dạng" on={() => editor.chain().focus().unsetAllMarks().clearNodes().run()}><RemoveFormatting className={ic} /></Btn>
    </div>
  );
}

export default RichEditor;
