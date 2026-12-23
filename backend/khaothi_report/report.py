"""Tính báo cáo từ gói số liệu của một mùa thi. Định nghĩa giống trang báo cáo của khảo thí:

- đăng ký còn hiệu lực: chờ lệ phí hoặc đã xác nhận;
- lượt dự thi: mọi lượt trừ lượt đã rút, không tính vòng thi thử (trừ khi chọn đúng đợt thi thử);
- có mặt, điểm, giải: khảo thí đã tính sẵn; điểm và giải chỉ có khi đã công bố."""

from collections import Counter, defaultdict

ACTIVE = ('PENDING_PAYMENT', 'CONFIRMED')
# Dưới số bài này thì không hiện điểm trung bình của nhóm (cùng ngưỡng với khảo thí).
MIN_SCORED = 5


def _rows(table):
    return [dict(zip(table['columns'], row)) for row in table['rows']]


def _mock_sittings(pack):
    mock = {row['id'] for row in pack['rounds'] if row['is_mock']}
    return {row['id'] for row in pack['sittings'] if row['round_id'] in mock}


def _average(entries):
    shares = [row['points'] / row['max_points'] * 100 for row in entries if row['points'] is not None and row['max_points']]
    return round(sum(shares) / len(shares), 1) if len(shares) >= MIN_SCORED else None


def _measure(entries):
    return {
        'entries': len(entries),
        'present': sum(row['present'] for row in entries),
        'absent': sum(row['status'] == 'ABSENT' for row in entries),
        'published': sum(row['result'] is not None for row in entries),
        'awards': sum(row['award'] is not None for row in entries),
        'average': _average(entries),
    }


def summarize(pack):
    """Một dòng của bảng các mùa thi."""
    mock = _mock_sittings(pack)
    entries = [r for r in _rows(pack['entries']) if r['status'] != 'WITHDRAWN' and r['sitting_id'] not in mock]
    return {
        'season': pack['season'],
        'registrations': sum(row['status'] in ACTIVE for row in _rows(pack['registrations'])),
        **_measure(entries),
        'fees': {name: pack['fees'][name] for name in ('expected', 'paid', 'refunded', 'outstanding')},
    }


def _groups(registrations, entries, key_of, label_of):
    """Đăng ký và lượt dự thi gộp theo khối, tỉnh, trường. Nhóm không rõ (None) xếp cuối."""
    counts, sat = Counter(), defaultdict(list)
    owner = {row['id']: key_of(row) for row in registrations}
    for row in registrations:
        if row['status'] in ACTIVE:
            counts[owner[row['id']]] += 1
    for row in entries:
        sat[owner[row['registration_id']]].append(row)
    return [
        {'key': key, 'label': label_of(key), 'registrations': counts[key], **_measure(sat[key])}
        for key in set(counts) | set(sat)
    ]


def _by_size(rows):
    return sorted(rows, key=lambda row: (row['key'] is None, -row['registrations'], str(row['label'])))


def _choices(counter, labels):
    return [{'key': key, 'label': label, 'count': counter[key]} for key, label in labels.items() if counter[key]]


def _fees(pack):
    months = defaultdict(lambda: [0, 0])
    for day, paid, refunded in pack['fees']['by_day']:
        months[day[:7]][0] += paid
        months[day[:7]][1] += refunded
    totals = {name: value for name, value in pack['fees'].items() if name != 'by_day'}
    return {
        **totals,
        'kept': totals['paid'] - totals['refunded'],
        'byMonth': [{'month': month, 'paid': paid, 'refunded': back} for month, (paid, back) in sorted(months.items())],
    }


def build(pack, labels, *, sitting=None, grade=None, province=None, with_fees=False):
    mock = _mock_sittings(pack)
    every = _rows(pack['registrations'])
    matched = {
        row['id']
        for row in every
        if (grade is None or row['grade'] == grade) and (province is None or row['province'] == province)
    }
    entries = [
        row
        for row in _rows(pack['entries'])
        if row['status'] != 'WITHDRAWN'
        and row['registration_id'] in matched
        and (row['sitting_id'] == sitting if sitting else row['sitting_id'] not in mock)
    ]
    if sitting:
        matched &= {row['registration_id'] for row in entries}
    registrations = [row for row in every if row['id'] in matched]
    active = [row for row in registrations if row['status'] in ACTIVE]
    schools = {row['code']: row for row in pack['schools']}
    by_sitting = defaultdict(list)
    for row in entries:
        by_sitting[row['sitting_id']].append(row)
    rounds = {row['id']: row for row in pack['rounds']}
    by_school = _groups(
        registrations,
        entries,
        lambda row: row['school_code'],
        lambda code: schools[code]['name'] if code else 'Chưa gắn trường trong danh mục',
    )
    for row in by_school:
        row['province'] = schools[row['key']]['province'] if row['key'] else None
    return {
        'season': pack['season'],
        'filters': {
            'sittings': [
                {'id': row['id'], 'label': f"{rounds[row['round_id']]['name']} · {row['name']}"} for row in pack['sittings']
            ],
            'grades': sorted({row['grade'] for row in every}),
            'provinces': sorted({row['province'] for row in every if row['province']}),
        },
        'totals': {
            'registrations': len(active),
            'confirmed': sum(row['status'] == 'CONFIRMED' for row in active),
            'unpaid': sum(row['fee_status'] == 'UNPAID' for row in active),
            **_measure(entries),
        },
        'byDay': [
            {'day': day, 'count': count} for day, count in sorted(Counter(row['registered_on'] for row in active).items())
        ],
        'byStatus': _choices(Counter(row['status'] for row in registrations), labels['registration_status']),
        'byFee': _choices(Counter(row['fee_status'] for row in active), labels['fee_status']),
        'byChannel': _choices(Counter(row['channel'] for row in active), labels['channel']),
        'byGrade': sorted(
            _groups(registrations, entries, lambda row: row['grade'], lambda value: f'Khối {value}'),
            key=lambda row: row['key'],
        ),
        'byProvince': _by_size(
            _groups(registrations, entries, lambda row: row['province'], lambda name: name or 'Chưa rõ tỉnh, thành phố')
        ),
        'bySchool': _by_size(by_school),
        'sittings': [
            {
                'id': row['id'],
                'name': row['name'],
                'round': rounds[row['round_id']]['name'],
                'isMock': rounds[row['round_id']]['is_mock'],
                'examDate': row['exam_date'],
                'status': row['status_label'],
                **_measure(by_sitting[row['id']]),
            }
            for row in pack['sittings']
            if (row['id'] == sitting if sitting else row['id'] not in mock)
        ],
        'awards': _choices(Counter(row['award'] for row in entries), labels['award']),
        'fees': _fees(pack) if with_fees else None,
    }
