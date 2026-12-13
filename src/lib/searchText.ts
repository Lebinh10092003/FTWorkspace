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

/** Chữ số của một truy vấn chỉ gồm số (SĐT, SBD, CCCD), bỏ dấu cách, chấm, gạch; "+84 9…" thành "09…". */
const queryDigits = (query: unknown) => {
  const text = String(query ?? '').trim();
  if (!/^[+\d\s.()-]+$/.test(text)) return '';
  const digits = text.replace(/\D/g, '');
  return digits.length >= 4 ? digits.replace(/^84(?=\d{9}$)/, '0') : '';
};

/** Số trong hồ sơ được ghi "0856 398 398", "0856.398.398" hay "+84856398398" vẫn khớp khi gõ liền.
 *  Mỗi cụm số chỉ nối trong một trường: các trường ghép bằng " | " (candidateSearchText). */
const matchesNumber = (haystack: string, query: unknown) => {
  const digits = queryDigits(query);
  if (!digits) return false;
  const runs: string[] = haystack.match(/\+?\d(?:[ .-]?\d)*/g) || [];
  return runs.some(run => {
    const value = run.replace(/\D/g, '');
    return value.includes(digits) || value.replace(/^84(?=\d{9}$)/, '0').includes(digits);
  });
};

/** Ngày "2015-10-30" còn được tìm theo "30/10/2015". */
const withDisplayDate = (value: string) => value.replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g, '$1-$2-$3 $3/$2/$1');

/** Ghép các trường của một thí sinh để tìm: tách bằng " | " để số của hai trường không dính vào nhau. */
export const candidateSearchText = (...fields: unknown[]) => fields
  .flat(2)
  .map(field => withDisplayDate(String(field ?? '').trim()))
  .filter(Boolean)
  .join(' | ');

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
  if (matchesNumber(haystack, query)) return true;
  // Mã viết liền hoặc có gạch: "FT01413", "ft 01413" vẫn ra "FT-01413".
  const joinCode = (text: string) => text.replace(/([a-z])[- ](?=\d)/g, '$1');
  if (/\d/.test(needle) && joinCode(haystack).includes(joinCode(needle))) return true;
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
