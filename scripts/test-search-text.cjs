const test = require('node:test');
const assert = require('node:assert/strict');

const { loadTsModule } = require('./load-ts-module.cjs');

// Chạy trên chính src/lib/searchText.ts.
const { matchesSearch } = loadTsModule('src/lib/searchText.ts');

// Candidate rows are searched as code + name + school + contests glued together.
const row = (code, name, school, contests) => code + name + school + contests;

test('several words must match whole words, the last one may be a prefix', () => {
  const query = 'Đào Tự An';
  assert.equal(matchesSearch(row('FT-01030', 'Đào Tự An', 'THCS Thành Công', 'FIMO'), query), true);
  assert.equal(matchesSearch(row('FT-00468', 'Đào Tuấn Hùng', 'Trường THCS Phú Túc', 'SIAIO'), query), false);
  assert.equal(matchesSearch(row('FT-00910', 'Đào Sơn Tùng', 'TRƯỜNG THCS XUÂN MAI', 'FIEO'), query), false);
  assert.equal(matchesSearch(row('FT-00939', 'Đào Anh Tuyết', 'THCS BA ĐÌNH', 'FIEO'), query), false);
  assert.equal(matchesSearch(row('FT-01133', 'Đào Nguyễn Tùng Lâm', 'Trường Tiểu Học Hoàng Diệu', 'FIMO'), query), false);
  // Still typing the last word.
  assert.equal(matchesSearch(row('FT-01030', 'Đào Tự An', 'THCS Thành Công', 'FIMO'), 'dao tu'), true);
  assert.equal(matchesSearch('Nguyễn Thị Hằng', 'nguyen thi h'), true);
});

test('one piece of text still matches anywhere, without accents', () => {
  assert.equal(matchesSearch(row('FT-01030', 'Đào Tự An', 'THCS Thành Công', 'FIMO'), 'FT-01030'), true);
  assert.equal(matchesSearch(row('FT-01030', 'Đào Tự An', 'THCS Thành Công', 'FIMO'), '01030'), true);
  assert.equal(matchesSearch('Đào Tuấn Hùng', 'uan'), true);
  assert.equal(matchesSearch(row('FT-01030', 'Đào Tự An', 'THCS Thành Công', 'FIMO'), 'thanh cong fimo'), true);
  assert.equal(matchesSearch('anything', ''), true);
});

test('words may come in any order and across fields', () => {
  assert.equal(matchesSearch(row('FT-01030', 'Đào Tự An', 'THCS Thành Công', 'FIMO'), 'an thanh cong'), true);
  assert.equal(matchesSearch(row('FT-01030', 'Đào Tự An', 'THCS Thành Công', 'FIMO'), 'fimo dao'), true);
});

test('a query typed with marks only matches the same marks', () => {
  const { sameFullName } = loadTsModule('src/lib/searchText.ts');
  const khanh = row('FT-00720', 'Nguyễn Minh Khanh', 'Trường THCS Trưng Vương', 'FIMO');
  const khanhAcute = row('FT-00999', 'Nguyễn Minh Khánh', 'THCS Cầu Giấy', 'FIMO');
  assert.equal(matchesSearch(khanh, 'Nguyễn Minh Khanh'), true);
  assert.equal(matchesSearch(khanhAcute, 'Nguyễn Minh Khanh'), false);
  assert.equal(matchesSearch(khanhAcute, 'Nguyễn Minh Khánh'), true);
  // Không dấu vẫn tìm rộng như cũ.
  assert.equal(matchesSearch(khanhAcute, 'nguyen minh khanh'), true);
  // Dấu đặt ở chữ khác ("Thuỵ" / "Thụy") vẫn là một.
  assert.equal(matchesSearch('Huỳnh Thuỵ Dạ Thảo', 'Huỳnh Thụy'), true);
  // Đang gõ dở chữ cuối có dấu.
  assert.equal(matchesSearch('Nguyễn Thị Hằng', 'Nguyễn Thị Hằ'), true);
  assert.equal(matchesSearch('Nguyễn Thị Hằng', 'Nguyễn Thị H'), true);
  assert.equal(sameFullName('Nguyễn Minh Khanh', 'nguyễn  minh khanh'), true);
  assert.equal(sameFullName('Trần Nguyễn Minh Khanh', 'Nguyễn Minh Khanh'), false);
  assert.equal(sameFullName('Nguyễn Minh Khánh', 'Nguyen Minh Khanh'), true);
});

test('candidate fields: phone, code, SBD, birth date typed in any common way (13/12/2026)', () => {
  const { candidateSearchText } = loadTsModule('src/lib/searchText.ts');
  const phong = candidateSearchText('FT150653', 'FT-00969', 'Lê Thanh Phong', '2015-10-30', 'Lớp 6', 'THCS Ba Đình', '0856 398 398', 'Ngocth.tah@vietcombank.com.vn');
  assert.equal(matchesSearch(phong, '0856398398'), true);
  assert.equal(matchesSearch(phong, '0856 398 398'), true);
  assert.equal(matchesSearch(phong, '+84 856 398 398'), true);
  assert.equal(matchesSearch(phong, '398398'), true);
  assert.equal(matchesSearch(phong, 'FT00969'), true);
  assert.equal(matchesSearch(phong, 'ft 00969'), true);
  assert.equal(matchesSearch(phong, '150653'), true);
  assert.equal(matchesSearch(phong, '30/10/2015'), true);
  assert.equal(matchesSearch(phong, 'ngocth.tah'), true);
  assert.equal(matchesSearch(phong, 'le thanh phong'), true);
  assert.equal(matchesSearch(phong, 'Lê Thanh Phong'), true);
  assert.equal(matchesSearch(phong, 'phong'), true);
  assert.equal(matchesSearch(phong, 'Nguyễn Thanh Phong'), false);
  // Số của hai trường liền nhau không ghép thành một số: lớp "6" + SĐT không ra "60856".
  assert.equal(matchesSearch(phong, '60856'), false);
  assert.equal(matchesSearch(candidateSearchText('Ngô An', '+84856398398'), '0856398398'), true);
});

test('Unicode written decomposed (NFD) still matches a composed query', () => {
  const decomposed = 'Lê Thanh Phong'.normalize('NFD');
  assert.equal(matchesSearch(decomposed, 'Lê Thanh Phong'), true);
  assert.equal(matchesSearch('Lê Thanh Phong', 'Lê Thanh Phong'.normalize('NFD')), true);
});
