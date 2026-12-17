const test = require('node:test');
const assert = require('node:assert/strict');

const { loadTsModule } = require('./load-ts-module.cjs');

// Test chạy trên chính src/lib/vnSpecialDays.ts.
const { lunarToSolar, specialDaysOfYear, specialDayMap } = loadTsModule('src/lib/vnSpecialDays.ts');

test('Tết Nguyên đán và Giỗ Tổ khớp lịch âm đã công bố', () => {
  assert.equal(lunarToSolar(1, 1, 2025), '2025-01-29');
  assert.equal(lunarToSolar(1, 1, 2026), '2026-02-17');
  assert.equal(lunarToSolar(1, 1, 2027), '2027-02-06');
  assert.equal(lunarToSolar(10, 3, 2025), '2025-04-07');
  assert.equal(lunarToSolar(10, 3, 2026), '2026-04-26');
  // 2025 có tháng 6 nhuận: các tháng sau đó vẫn đúng.
  assert.equal(lunarToSolar(15, 8, 2025), '2025-10-06');
});

test('năm 2027 có đủ lễ quốc gia, ngày kỷ niệm và mốc năm học', () => {
  const days = specialDaysOfYear(2027);
  const byDate = Object.fromEntries(days.map(item => [item.date, item]));
  assert.equal(byDate['2027-02-05'].name, 'Nghỉ Tết · Giao thừa');
  assert.equal(byDate['2027-02-06'].kind, 'holiday');
  assert.equal(byDate['2027-02-09'].name, 'Nghỉ Tết · Mùng 4');
  assert.equal(byDate['2027-03-08'].kind, 'observance');
  assert.equal(byDate['2027-10-20'].name, 'Phụ nữ Việt Nam');
  assert.equal(byDate['2027-11-24'].name, 'Ngày Văn hóa Việt Nam');
  assert.equal(byDate['2027-11-20'].kind, 'school');
  assert.equal(byDate['2027-09-05'].name, 'Khai giảng năm học');
  assert.deepEqual(days.map(item => item.date), [...days.map(item => item.date)].sort());
});

test('bản đồ ngày gộp nhiều năm', () => {
  const map = specialDayMap([2026, 2027, 2026]);
  assert.equal(map.get('2026-09-02')[0].name, 'Quốc khánh');
  assert.equal(map.get('2027-01-01')[0].name, 'Tết Dương lịch');
});
