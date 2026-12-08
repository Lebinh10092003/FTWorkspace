"""Cấu hình chấm điểm của một vòng thi (chốt 08/12/2026).

Mỗi vòng trong ``ExamSession.rounds`` có thể khai:

* ``maxScore`` — điểm tối đa. Một số ("100") hoặc theo khối
  ("6: 105; 7-9: 150"); phần không có khối là mặc định ("6: 105; 150").
* ``passPercent`` — mốc đạt theo tỷ lệ điểm (ví dụ 50). Để trống khi vòng
  xét giải thay vì đạt/không đạt.
* ``scoreReleaseDate`` — ngày công bố điểm trên trang tra cứu. Điểm không
  bao giờ công bố trước ngày thi + 3 ngày; ngày khai muộn hơn thì theo ngày đó.

Quilgo dùng cấu hình này để ghi "45/100", "45%" và kết quả đạt/không đạt;
trang tra cứu công khai dùng nó để biết khi nào được hiện điểm.
"""
import datetime
import re

from .registration_window import clean_iso_date
from .sync import parse_exam_date

SCORE_RELEASE_DELAY_DAYS = 3
PASS_LABEL = 'Đã vượt qua {round}'
FAIL_LABEL = 'Chưa vượt qua {round}'
_NUMBER = r'\d+(?:[.,]\d+)?'


def _number(value):
    try:
        return float(str(value).strip().replace(',', '.'))
    except (TypeError, ValueError):
        return None


def clean_max_score(value):
    """Keep only a readable "100" or "6: 105; 7-9: 150" specification."""
    text = ' '.join(str(value or '').split())[:200]
    return text if parse_max_score(text) else ''


def clean_pass_percent(value):
    number = _number(value) if str(value or '').strip() else None
    return number if number is not None and 0 < number <= 100 else None


def clean_round_scoring(raw):
    """Scoring fields of one round as stored in ``ExamSession.rounds``."""
    raw = raw if isinstance(raw, dict) else {}
    return {
        'maxScore': clean_max_score(raw.get('maxScore')),
        'passPercent': clean_pass_percent(raw.get('passPercent')),
        'scoreReleaseDate': clean_iso_date(raw.get('scoreReleaseDate')),
    }


def parse_max_score(text):
    """{'default': 150.0, (6, 6): 105.0, (7, 9): 150.0} or {} when invalid."""
    parsed = {}
    for part in re.split(r'[;\n]+', str(text or '')):
        part = part.strip()
        if not part:
            continue
        match = re.fullmatch(rf'(?:(?:khối|khoi|k|lớp|lop)?\s*(\d{{1,2}})\s*(?:-\s*(\d{{1,2}}))?\s*:\s*)?({_NUMBER})', part, re.IGNORECASE)
        if not match:
            return {}
        value = _number(match.group(3))
        if not value or value <= 0:
            return {}
        if match.group(1):
            low = int(match.group(1))
            parsed[(low, int(match.group(2) or low))] = value
        else:
            parsed['default'] = value
    return parsed


def max_score_for(round_config, grade):
    parsed = parse_max_score((round_config or {}).get('maxScore'))
    grade_number = re.search(r'\d{1,2}', str(grade or ''))
    if grade_number:
        number = int(grade_number.group())
        for key, value in parsed.items():
            if key != 'default' and key[0] <= number <= key[1]:
                return value
    return parsed.get('default')


def round_config(session, round_id):
    return next((item for item in (getattr(session, 'rounds', None) or [])
                 if isinstance(item, dict) and str(item.get('id') or '') == str(round_id or '')), {})


def _plain(number):
    text = f'{number:.2f}'.rstrip('0').rstrip('.')
    return text.replace('.', ',')


def formatted_score(raw_score, round_config, grade, round_name=''):
    """(score, score_rate, result) for a raw score, or None without a max score.

    ``result`` is '' when the round has no pass mark (award rounds).
    """
    raw = str(raw_score or '').strip()
    match = re.fullmatch(rf'({_NUMBER})(?:\s*/\s*({_NUMBER}))?', raw)
    if not match:
        return None
    value = _number(match.group(1))
    maximum = _number(match.group(2)) if match.group(2) else max_score_for(round_config, grade)
    if value is None or not maximum:
        return None
    rate = value / maximum * 100
    pass_percent = (round_config or {}).get('passPercent')
    name = str(round_name or (round_config or {}).get('name') or 'vòng thi').strip()
    result = ''
    if pass_percent:
        result = (PASS_LABEL if rate >= float(pass_percent) else FAIL_LABEL).format(round=name)
    return f'{_plain(value)}/{_plain(maximum)}', f'{_plain(rate)}%', result


def automatic_results(round_name):
    name = str(round_name or 'vòng thi').strip()
    return {PASS_LABEL.format(round=name), FAIL_LABEL.format(round=name)}


def score_release_date(round_config, exam_date):
    """First day the score of a round taken on ``exam_date`` may be shown, or None."""
    exam_day = parse_exam_date(exam_date)
    if not exam_day:
        return None
    earliest = datetime.date.fromisoformat(exam_day) + datetime.timedelta(days=SCORE_RELEASE_DELAY_DAYS)
    configured = clean_iso_date((round_config or {}).get('scoreReleaseDate'))
    if configured and datetime.date.fromisoformat(configured) > earliest:
        return datetime.date.fromisoformat(configured)
    return earliest
