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

/** A query of several words matches when every word but the last is a whole word
 *  of the text and the last one starts a word (it may still be being typed), so
 *  "Đào Tự An" no longer finds "Đào Tuấn Hùng" or "Đào Anh Tuyết". A query found
 *  as one piece (a code, part of a name) still matches as before. */
export const matchesSearch = (value: unknown, query: unknown) => {
  const needle = normalizeSearchText(query);
  if (!needle) return true;
  const haystack = normalizeSearchText(splitGluedFields(value));
  if (haystack.includes(needle)) return true;
  const tokens = needle.split(' ').map(token => token.replace(/[^a-z0-9]/g, '')).filter(Boolean);
  if (tokens.length < 2) return false;
  const words = haystack.split(/[^a-z0-9]+/).filter(Boolean);
  return tokens.every((token, index) => index === tokens.length - 1
    ? words.some(word => word.startsWith(token))
    : words.includes(token));
};