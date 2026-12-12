/** Accent-insensitive comparison for Vietnamese search inputs. */
export const normalizeSearchText = (value: unknown) => String(value ?? '')
  .normalize('NFD')
  .replace(/[\u0300-\u036f]/g, '')
  .replace(/[\u0111\u0110]/g, character => character === '\u0110' ? 'D' : 'd')
  .toLocaleLowerCase('vi-VN')
  .replace(/\s+/g, ' ')
  .trim();

/** Chuỗi an toàn cho URL / tên file: "Đào tạo số" → "dao-tao-so". */
export const slugify = (value: unknown, maxLength?: number) => {
  const slug = normalizeSearchText(value).replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
  return maxLength ? slug.slice(0, maxLength) : slug;
};

/** Callers often glue fields together ("FT-01030Đào Tự AnTHCS Thành CôngFIMO");
 *  put a word break where a lowercase letter or digit meets an uppercase letter. */
const splitGluedFields = (value: unknown) => String(value ?? '').replace(/(\p{Ll}|\d)(\p{Lu})/gu, '$1 $2');

// Dấu thanh (huyền, sắc, ngã, hỏi, nặng); dấu mũ, trăng, móc vẫn thuộc chữ cái.
const TONE_MARKS = /[\u0300\u0301\u0303\u0309\u0323]/g;

/** "Khánh" → {base: "khanh", tones: "́"}; "Thuỵ" và "Thụy" ra cùng một khóa dù dấu đặt ở chữ khác. */
const syllable = (word: string) => {
  const decomposed = word.normalize('NFD').toLocaleLowerCase('vi-VN');
  return {
    base: decomposed.replace(TONE_MARKS, '').normalize('NFC'),
    tones: (decomposed.match(TONE_MARKS) || []).sort().join(''),
  };
};

const accentedWords = (value: unknown) => String(value ?? '').normalize('NFC').split(/[^\p{L}\p{N}]+/u).filter(Boolean).map(syllable);

/** Truy vấn có gõ dấu (kể cả chữ đ) thì phải khớp đúng dấu: "Nguyễn Minh Khanh" không ra "Nguyễn Minh Khánh". */
export const hasVietnameseMarks = (value: unknown) => {
  const text = String(value ?? '').normalize('NFC').toLocaleLowerCase('vi-VN');
  return /[đ]/.test(text) || text.normalize('NFD') !== text.normalize('NFD').replace(/[\u0300-\u036f]/g, '');
};

/** A query of several words matches when every word but the last is a whole word
 *  of the text and the last one starts a word (it may still be being typed), so
 *  "Đào Tự An" no longer finds "Đào Tuấn Hùng" or "Đào Anh Tuyết". A query found
 *  as one piece (a code, part of a name) still matches as before. A query typed
 *  with Vietnamese marks only matches the same marks (12/12/2026). */
export const matchesSearch = (value: unknown, query: unknown) => {
  const needle = normalizeSearchText(query);
  if (!needle) return true;
  if (hasVietnameseMarks(query)) {
    const tokens = accentedWords(query);
    const words = accentedWords(splitGluedFields(value));
    return tokens.length > 0 && tokens.every((token, index) => index === tokens.length - 1
      ? words.some(word => word.base === token.base ? word.tones === token.tones
        : word.base.startsWith(token.base) && [...token.tones].every(mark => word.tones.includes(mark)))
      : words.some(word => word.base === token.base && word.tones === token.tones));
  }
  const haystack = normalizeSearchText(splitGluedFields(value));
  if (haystack.includes(needle)) return true;
  const tokens = needle.split(' ').map(token => token.replace(/[^a-z0-9]/g, '')).filter(Boolean);
  if (tokens.length < 2) return false;
  const words = haystack.split(/[^a-z0-9]+/).filter(Boolean);
  return tokens.every((token, index) => index === tokens.length - 1
    ? words.some(word => word.startsWith(token))
    : words.includes(token));
};

/** Cùng họ tên đầy đủ (đúng dấu khi truy vấn có dấu): dùng để chỉ hiện đúng người khi gõ trọn họ tên. */
export const sameFullName = (name: unknown, query: unknown) => {
  if (hasVietnameseMarks(query)) {
    const key = (value: unknown) => accentedWords(value).map(word => word.base + word.tones).join(' ');
    return key(name) !== '' && key(name) === key(query);
  }
  return normalizeSearchText(name) !== '' && normalizeSearchText(name) === normalizeSearchText(query);
};
