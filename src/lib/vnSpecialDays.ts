/* Ngày lễ quốc gia và mốc chung của ngành giáo dục (chốt 17/12/2026) cho Lịch thi Khảo thí.
   Ngày âm lịch (Tết Nguyên đán, Giỗ Tổ) tính theo thuật toán âm lịch Việt Nam của Hồ Ngọc Đức, múi giờ UTC+7. */

export type SpecialDayKind = 'holiday' | 'observance' | 'school';

export type SpecialDay = {
  date: string;
  name: string;
  kind: SpecialDayKind;
};

export const SPECIAL_DAY_KIND_LABEL: Record<SpecialDayKind, string> = {
  holiday: 'Nghỉ lễ',
  observance: 'Ngày kỷ niệm',
  school: 'Mốc năm học',
};

const TIME_ZONE = 7;
const INT = Math.floor;

function jdFromDate(day: number, month: number, year: number) {
  const a = INT((14 - month) / 12);
  const y = year + 4800 - a;
  const m = month + 12 * a - 3;
  const jd = day + INT((153 * m + 2) / 5) + 365 * y + INT(y / 4) - INT(y / 100) + INT(y / 400) - 32045;
  return jd < 2299161 ? day + INT((153 * m + 2) / 5) + 365 * y + INT(y / 4) - 32083 : jd;
}

function jdToDate(jd: number): [number, number, number] {
  let b = 0;
  let c = jd + 32082;
  if (jd > 2299160) {
    const a = jd + 32044;
    b = INT((4 * a + 3) / 146097);
    c = a - INT((b * 146097) / 4);
  }
  const d = INT((4 * c + 3) / 1461);
  const e = c - INT((1461 * d) / 4);
  const m = INT((5 * e + 2) / 153);
  return [e - INT((153 * m + 2) / 5) + 1, m + 3 - 12 * INT(m / 10), b * 100 + d - 4800 + INT(m / 10)];
}

function newMoon(k: number) {
  const T = k / 1236.85;
  const T2 = T * T;
  const T3 = T2 * T;
  const dr = Math.PI / 180;
  let jd1 = 2415020.75933 + 29.53058868 * k + 0.0001178 * T2 - 0.000000155 * T3;
  jd1 += 0.00033 * Math.sin((166.56 + 132.87 * T - 0.009173 * T2) * dr);
  const M = 359.2242 + 29.10535608 * k - 0.0000333 * T2 - 0.00000347 * T3;
  const Mpr = 306.0253 + 385.81691806 * k + 0.0107306 * T2 + 0.00001236 * T3;
  const F = 21.2964 + 390.67050646 * k - 0.0016528 * T2 - 0.00000239 * T3;
  let C1 = (0.1734 - 0.000393 * T) * Math.sin(M * dr) + 0.0021 * Math.sin(2 * dr * M);
  C1 = C1 - 0.4068 * Math.sin(Mpr * dr) + 0.0161 * Math.sin(dr * 2 * Mpr);
  C1 -= 0.0004 * Math.sin(dr * 3 * Mpr);
  C1 = C1 + 0.0104 * Math.sin(dr * 2 * F) - 0.0051 * Math.sin(dr * (M + Mpr));
  C1 = C1 - 0.0074 * Math.sin(dr * (M - Mpr)) + 0.0004 * Math.sin(dr * (2 * F + M));
  C1 = C1 - 0.0004 * Math.sin(dr * (2 * F - M)) - 0.0006 * Math.sin(dr * (2 * F + Mpr));
  C1 = C1 + 0.001 * Math.sin(dr * (2 * F - Mpr)) + 0.0005 * Math.sin(dr * (2 * Mpr + M));
  const deltat = T < -11
    ? 0.001 + 0.000839 * T + 0.0002261 * T2 - 0.00000845 * T3 - 0.000000081 * T * T3
    : -0.000278 + 0.000265 * T + 0.000262 * T2;
  return jd1 + C1 - deltat;
}

function sunLongitude(jdn: number) {
  const T = (jdn - 2451545.0) / 36525;
  const T2 = T * T;
  const dr = Math.PI / 180;
  const M = 357.5291 + 35999.0503 * T - 0.0001559 * T2 - 0.00000048 * T * T2;
  const L0 = 280.46645 + 36000.76983 * T + 0.0003032 * T2;
  let DL = (1.9146 - 0.004817 * T - 0.000014 * T2) * Math.sin(dr * M);
  DL = DL + (0.019993 - 0.000101 * T) * Math.sin(dr * 2 * M) + 0.00029 * Math.sin(dr * 3 * M);
  let L = (L0 + DL) * dr;
  L -= Math.PI * 2 * INT(L / (Math.PI * 2));
  return L;
}

const sunSector = (dayNumber: number) => INT((sunLongitude(dayNumber - 0.5 - TIME_ZONE / 24) / Math.PI) * 6);
const newMoonDay = (k: number) => INT(newMoon(k) + 0.5 + TIME_ZONE / 24);

function lunarMonth11(year: number) {
  const k = INT((jdFromDate(31, 12, year) - 2415021) / 29.530588853);
  const nm = newMoonDay(k);
  return sunSector(nm) >= 9 ? newMoonDay(k - 1) : nm;
}

function leapMonthOffset(a11: number) {
  const k = INT((a11 - 2415021.076998695) / 29.530588853 + 0.5);
  let i = 1;
  let arc = sunSector(newMoonDay(k + i));
  let last: number;
  do {
    last = arc;
    i += 1;
    arc = sunSector(newMoonDay(k + i));
  } while (arc !== last && i < 14);
  return i - 1;
}

/** Ngày dương lịch (YYYY-MM-DD) của một ngày âm lịch, không tính tháng nhuận. */
export function lunarToSolar(lunarDay: number, lunarMonth: number, lunarYear: number) {
  const a11 = lunarMonth < 11 ? lunarMonth11(lunarYear - 1) : lunarMonth11(lunarYear);
  const b11 = lunarMonth < 11 ? lunarMonth11(lunarYear) : lunarMonth11(lunarYear + 1);
  const k = INT(0.5 + (a11 - 2415021.076998695) / 29.530588853);
  let off = lunarMonth - 11;
  if (off < 0) off += 12;
  if (b11 - a11 > 365 && off >= leapMonthOffset(a11)) off += 1;
  return isoOf(jdToDate(newMoonDay(k + off) + lunarDay - 1));
}

const pad = (value: number) => String(value).padStart(2, '0');
const isoOf = ([day, month, year]: [number, number, number]) => `${year}-${pad(month)}-${pad(day)}`;
const shiftDays = (iso: string, days: number) => {
  const [year, month, day] = iso.split('-').map(Number);
  return isoOf(jdToDate(jdFromDate(day, month, year) + days));
};

/** Các ngày đặc biệt của một năm dương lịch, sắp theo ngày. */
export function specialDaysOfYear(year: number): SpecialDay[] {
  const fixed = (month: number, day: number, name: string, kind: SpecialDayKind): SpecialDay =>
    ({ date: `${year}-${pad(month)}-${pad(day)}`, name, kind });
  const tet = lunarToSolar(1, 1, year);
  const days: SpecialDay[] = [
    fixed(1, 1, 'Tết Dương lịch', 'holiday'),
    // Bộ luật Lao động: nghỉ Tết Nguyên đán 5 ngày; lịch nghỉ cụ thể do Chính phủ công bố mỗi năm.
    { date: shiftDays(tet, -1), name: 'Nghỉ Tết · Giao thừa', kind: 'holiday' },
    { date: tet, name: 'Mùng 1 Tết Nguyên đán', kind: 'holiday' },
    { date: shiftDays(tet, 1), name: 'Mùng 2 Tết', kind: 'holiday' },
    { date: shiftDays(tet, 2), name: 'Mùng 3 Tết', kind: 'holiday' },
    { date: shiftDays(tet, 3), name: 'Nghỉ Tết · Mùng 4', kind: 'holiday' },
    fixed(3, 8, 'Quốc tế Phụ nữ', 'observance'),
    { date: lunarToSolar(10, 3, year), name: 'Giỗ Tổ Hùng Vương', kind: 'holiday' },
    fixed(4, 30, 'Giải phóng miền Nam', 'holiday'),
    fixed(5, 1, 'Quốc tế Lao động', 'holiday'),
    fixed(5, 31, 'Hạn kết thúc năm học', 'school'),
    fixed(9, 2, 'Quốc khánh', 'holiday'),
    fixed(9, 5, 'Khai giảng năm học', 'school'),
    fixed(10, 20, 'Phụ nữ Việt Nam', 'observance'),
    fixed(11, 20, 'Nhà giáo Việt Nam', 'school'),
    fixed(11, 24, 'Ngày Văn hóa Việt Nam', 'holiday'),
  ];
  return days.sort((a, b) => a.date.localeCompare(b.date));
}

/** Tra ngày đặc biệt theo ngày ISO cho các năm cần hiện. */
export function specialDayMap(years: number[]) {
  const map = new Map<string, SpecialDay[]>();
  for (const year of [...new Set(years)]) {
    for (const item of specialDaysOfYear(year)) map.set(item.date, [...(map.get(item.date) || []), item]);
  }
  return map;
}
