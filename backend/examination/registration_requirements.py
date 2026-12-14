"""Requirements verified against the FIMO/FIEO form supplied on 11/11/2026; FIAIO/FISO share the
same form from 14/12/2026 (Phiếu đăng ký FIMO, FIEO, FIAIO và FISO)."""

FERMAT_CODES = {'FIMO', 'FIEO', 'FIAIO', 'FISO'}
# Khối lớp nhận đăng ký; FIAIO chỉ dành cho lớp 3–5 (chốt 14/12/2026).
FERMAT_GRADES = {'FIAIO': (3, 5)}
FERMAT_REQUIRED_FIELDS = ('name', 'birthDate', 'identity', 'school', 'grade', 'className',
                          'email', 'submitterEmail', 'phone', 'city', 'ward', 'address')
PROVINCES = ['TP. Hà Nội', 'TP. HCM', 'TP. Hải Phòng', 'TP. Đà Nẵng', 'TP. Huế', 'TP. Đồng Nai',
             'TP. Cần Thơ', 'Tuyên Quang', 'Cao Bằng', 'Lai Châu', 'Lào Cai', 'Thái Nguyên',
             'Điện Biên', 'Lạng Sơn', 'Sơn La', 'Phú Thọ', 'Bắc Ninh', 'Quảng Ninh', 'Hưng Yên',
             'Ninh Bình', 'Thanh Hóa', 'Nghệ An', 'Hà Tĩnh', 'Quảng Trị', 'Quảng Ngãi', 'Gia Lai',
             'Đắk Lắk', 'Khánh Hòa', 'Lâm Đồng', 'Tây Ninh', 'Đồng Tháp', 'An Giang', 'Vĩnh Long', 'Cà Mau']


def grade_range(code):
    return FERMAT_GRADES.get(code, (1, 9))


def requirement_for(code):
    if code in FERMAT_CODES:
        low, high = grade_range(code)
        return {'requiredFields': list(FERMAT_REQUIRED_FIELDS), 'proofRequired': True,
                'minGrade': low, 'maxGrade': high}
    return {'requiredFields': [], 'proofRequired': False}


def effective_fields(content, codes):
    required = {key for code in codes for key in requirement_for(code)['requiredFields']}
    return [dict(field, required=field['required'] or field['key'] in required) for field in content['fields']]
