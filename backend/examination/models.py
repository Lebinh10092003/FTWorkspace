import uuid
from django.db import models


class Competition(models.Model):
    id = models.CharField(max_length=255, primary_key=True)
    code = models.CharField(max_length=100)
    name = models.CharField(max_length=255)
    parent = models.CharField(max_length=100)
    organizer = models.CharField(max_length=255)
    sort_key = models.CharField(max_length=255)
    created_by = models.CharField(max_length=255, blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.code})"

class ExamSession(models.Model):
    id = models.CharField(max_length=255, primary_key=True)
    competition_id = models.CharField(max_length=255)
    code = models.CharField(max_length=100)
    name = models.CharField(max_length=255)
    parent = models.CharField(max_length=100)
    organizer = models.CharField(max_length=255)
    time = models.CharField(max_length=100)
    candidates_count = models.IntegerField(default=0)  # maps to candidates count in node
    national = models.CharField(max_length=100, blank=True, null=True)
    national_date = models.CharField(max_length=100, blank=True, null=True)
    international = models.CharField(max_length=100, blank=True, null=True)
    international_date = models.CharField(max_length=100, blank=True, null=True)
    phase = models.CharField(max_length=50, default='Chuẩn bị')
    note = models.TextField(blank=True, null=True)
    rounds = models.JSONField(default=list, blank=True)
    sort_key = models.CharField(max_length=255)
    created_by = models.CharField(max_length=255, blank=True, null=True)
    registration_sheet_url = models.CharField(max_length=1000, blank=True, default='')
    registration_sheet_tab = models.CharField(max_length=255, blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

class Candidate(models.Model):
    id = models.CharField(max_length=255, primary_key=True)
    code = models.CharField(max_length=100)
    name = models.CharField(max_length=255)
    school = models.CharField(max_length=255, blank=True, null=True)
    class_name = models.CharField(max_length=100, blank=True, null=True)  # maps to className
    city = models.CharField(max_length=100, blank=True, null=True)
    ward = models.CharField(max_length=255, blank=True, null=True)
    nationality = models.CharField(max_length=100, blank=True, null=True)
    grade = models.CharField(max_length=50, blank=True, null=True)
    contests = models.CharField(max_length=1000, blank=True, null=True)
    achievement = models.CharField(max_length=1000, blank=True, null=True)
    highest_round = models.CharField(max_length=255, blank=True, null=True)
    email = models.CharField(max_length=255, blank=True, null=True)
    parent = models.CharField(max_length=255, blank=True, null=True)
    phone = models.CharField(max_length=255, blank=True, null=True)
    identity = models.CharField(max_length=100, blank=True, null=True)
    address = models.CharField(max_length=1000, blank=True, null=True)
    birth_date = models.CharField(max_length=100, blank=True, null=True)
    session_ids = models.JSONField(default=list, blank=True)  # maps to sessionIds
    exam_history = models.JSONField(default=list, blank=True)
    sort_key = models.CharField(max_length=255)
    updated = models.CharField(max_length=100, blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

class CandidateParticipation(models.Model):
    """A candidate's membership in one yearly exam session/source tab."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE, related_name='participations')
    session = models.ForeignKey(ExamSession, on_delete=models.CASCADE, related_name='participations')
    source = models.CharField(max_length=1000, blank=True, default='')
    subject = models.CharField(max_length=255, blank=True, default='')
    category = models.CharField(max_length=255, blank=True, default='')
    registration_method = models.CharField(max_length=255, blank=True, default='')
    registration_unit = models.CharField(max_length=1000, blank=True, default='')
    team_name = models.CharField(max_length=1000, blank=True, default='')
    exam_language = models.CharField(max_length=100, blank=True, default='')
    general_note = models.TextField(blank=True, default='')
    certificate_link = models.CharField(max_length=2000, blank=True, default='')
    registration_data = models.JSONField(default=dict, blank=True)
    school_registration = models.ForeignKey('SchoolRegistration', null=True, blank=True, on_delete=models.PROTECT, related_name='participations')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['candidate', 'session'], name='unique_candidate_participation_per_session'),
        ]

    def __str__(self):
        return f"{self.candidate.code} / {self.session.code}"


class CandidateSheetOutbox(models.Model):
    """Durable, coalesced export request for one candidate."""
    candidate_id = models.CharField(max_length=255, primary_key=True)
    revision = models.UUIDField(default=uuid.uuid4)
    enqueued_at = models.DateTimeField(auto_now=True)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True, default='')


class SessionSheetOutbox(models.Model):
    """New session memberships waiting to be appended to their linked Sheets."""
    candidate_id = models.CharField(max_length=255)
    session_id = models.CharField(max_length=255)
    revision = models.UUIDField(default=uuid.uuid4)
    enqueued_at = models.DateTimeField(auto_now=True)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True, default='')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['candidate_id', 'session_id'], name='unique_session_sheet_outbox')]


class SchoolRegistration(models.Model):
    """A school's reconciliation request (yêu cầu đối soát) for one session.

    Later imports join the latest request while accounting has not processed
    its bill; once it has, new registrations open the next request
    (``sequence`` 2, 3…) with a bill of its own (chốt 01/12/2026).
    """
    partner_id = models.CharField(max_length=255)
    session = models.ForeignKey(ExamSession, on_delete=models.PROTECT)
    sequence = models.PositiveSmallIntegerField(default=1)
    school = models.CharField(max_length=255)
    contact = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['partner_id', 'session', 'sequence'], name='unique_school_registration_request')]


class ExaminationBillingRecord(models.Model):
    """Accounting facts for one registration; Sheet imports never overwrite these."""
    participation = models.OneToOneField(CandidateParticipation, null=True, blank=True, on_delete=models.CASCADE, related_name='billing')
    school_registration = models.OneToOneField(SchoolRegistration, null=True, blank=True, on_delete=models.CASCADE, related_name='billing')
    amount = models.DecimalField(max_digits=12, decimal_places=0, null=True, blank=True)
    transfer_status = models.CharField(max_length=20, default='pending')
    transfer_reference = models.CharField(max_length=255, blank=True, default='')
    transfer_confirmed_at = models.DateTimeField(null=True, blank=True)
    transfer_confirmed_by = models.CharField(max_length=255, blank=True, default='')
    invoice_status = models.CharField(max_length=20, default='pending')
    invoice_number = models.CharField(max_length=255, blank=True, default='')
    invoice_checked_at = models.DateTimeField(null=True, blank=True)
    invoice_checked_by = models.CharField(max_length=255, blank=True, default='')
    seen_by_accountant = models.BooleanField(default=False)
    note = models.TextField(blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=(models.Q(participation__isnull=False, school_registration__isnull=True) | models.Q(participation__isnull=True, school_registration__isnull=False)), name='billing_has_one_owner')]


class UnmatchedTransfer(models.Model):
    """A bank transfer awaiting a candidate match from Khảo thí."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    amount = models.DecimalField(max_digits=12, decimal_places=0)
    reference = models.CharField(max_length=255, blank=True, default='')
    note = models.TextField(blank=True, default='')
    image = models.BinaryField(null=True, blank=True)
    image_type = models.CharField(max_length=50, blank=True, default='')
    status = models.CharField(max_length=20, default='open')
    resolution_note = models.TextField(blank=True, default='')
    matched_participation = models.ForeignKey(CandidateParticipation, null=True, blank=True, on_delete=models.SET_NULL)
    created_by = models.CharField(max_length=255)
    resolved_by = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class TransferProof(models.Model):
    """Private images with an explicit destination session and durable Drive status."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    billing = models.ForeignKey(ExaminationBillingRecord, null=True, blank=True, on_delete=models.CASCADE, related_name='proofs')
    unmatched = models.ForeignKey(UnmatchedTransfer, null=True, blank=True, on_delete=models.CASCADE, related_name='proofs')
    session = models.ForeignKey(ExamSession, null=True, blank=True, on_delete=models.PROTECT)
    image = models.BinaryField()
    image_type = models.CharField(max_length=50)
    filename = models.CharField(max_length=255)
    created_by = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    drive_file_id = models.CharField(max_length=255, blank=True, default='')
    drive_folder_id = models.CharField(max_length=255, blank=True, default='')
    drive_status = models.CharField(max_length=30, default='pending_configuration')
    drive_error = models.TextField(blank=True, default='')

    class Meta:
        constraints = [models.CheckConstraint(condition=(models.Q(billing__isnull=False, unmatched__isnull=True) | models.Q(billing__isnull=True, unmatched__isnull=False)), name='proof_has_one_owner')]


class FormRegistrationLink(models.Model):
    """Stable identity for a form row and its selected competition."""
    spreadsheet_id = models.CharField(max_length=100)
    sheet_tab = models.CharField(max_length=255)
    source_uid = models.CharField(max_length=255)
    session = models.ForeignKey(ExamSession, on_delete=models.CASCADE)
    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE)
    source_row = models.PositiveIntegerField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['spreadsheet_id', 'sheet_tab', 'source_uid', 'session'],
            name='unique_form_registration_session',
        )]


class ExamRegistrationPage(models.Model):
    """Singleton editor with separate draft and published registration content."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    draft_content = models.JSONField(default=dict, blank=True)
    published_content = models.JSONField(default=dict, blank=True)
    published = models.BooleanField(default=True)
    published_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.CharField(max_length=255, blank=True, default='')


class PublicExamRegistration(models.Model):
    """One public submission, with an idempotent Sheet export and private proof."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_key = models.UUIDField(unique=True)
    candidate = models.ForeignKey(Candidate, on_delete=models.PROTECT, related_name='public_registrations')
    contest_codes = models.JSONField(default=list)
    payment_declared = models.BooleanField(default=False)
    proof = models.BinaryField(null=True, blank=True)
    proof_type = models.CharField(max_length=50, blank=True, default='')
    sheet_rows = models.JSONField(default=dict, blank=True)
    sheet_status = models.CharField(max_length=20, default='pending')
    sheet_error = models.TextField(blank=True, default='')
    source_ip_hash = models.CharField(max_length=64, blank=True, default='', db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class ExamRoom(models.Model):
    """A reusable room definition belonging to one configured session round."""
    MODE_IN_PERSON = 'IN_PERSON'
    MODE_ONLINE = 'ONLINE'
    MODE_CHOICES = [
        (MODE_IN_PERSON, 'Trực tiếp'),
        (MODE_ONLINE, 'Trực tuyến'),
    ]
    STRATEGY_BALANCED = 'BALANCED'
    STRATEGY_CAPACITY = 'CAPACITY'
    STRATEGY_CHOICES = [
        (STRATEGY_BALANCED, 'Chia đều'),
        (STRATEGY_CAPACITY, 'Theo sức chứa tối đa'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(ExamSession, on_delete=models.CASCADE, related_name='exam_rooms')
    round_id = models.CharField(max_length=255)
    occurrence_id = models.CharField(max_length=255, blank=True, default='', db_index=True)
    round_name = models.CharField(max_length=255)
    common_name = models.CharField(max_length=255)
    room_number = models.CharField(max_length=100)
    label = models.CharField(max_length=500)
    mode = models.CharField(max_length=20, choices=MODE_CHOICES)
    location = models.CharField(max_length=1000, blank=True, default='')
    link = models.CharField(max_length=2000, blank=True, default='')
    exam_link = models.CharField(max_length=2000, blank=True, default='')
    allocation_strategy = models.CharField(max_length=20, choices=STRATEGY_CHOICES, default=STRATEGY_BALANCED)
    capacity = models.PositiveIntegerField(null=True, blank=True)
    position = models.PositiveIntegerField(default=0)
    created_by = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['position', 'room_number']
        constraints = [
            models.UniqueConstraint(
                fields=['session', 'round_id', 'occurrence_id', 'room_number'],
                name='unique_exam_room_number_per_occurrence',
            ),
        ]

    def __str__(self):
        return f"{self.session.code} / {self.round_name} / {self.label}"


class ExamInvigilationShift(models.Model):
    """Employee duties, independent of the legacy automatic room allocator."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(ExamSession, on_delete=models.CASCADE, related_name='invigilation_shifts')
    # A real duty reads its candidates live from this room's assignments; only
    # demo duties keep a stored roster.
    exam_room = models.ForeignKey(ExamRoom, null=True, blank=True, on_delete=models.SET_NULL, related_name='invigilation_shifts')
    occurrence_id = models.CharField(max_length=255)
    round_name = models.CharField(max_length=255)
    label = models.CharField(max_length=255)
    room_number = models.CharField(max_length=100)
    room_link = models.CharField(max_length=2000, blank=True, default='')
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    invigilators = models.ManyToManyField('authentication.UserProfile', related_name='exam_duties', blank=True)
    invigilator_label = models.CharField(max_length=255, blank=True, default='')
    # Secret link for invigilators without a Workspace account (/coi-thi/<token>);
    # blank means no guest access. Rotating or clearing it revokes the old link.
    guest_token = models.CharField(max_length=64, blank=True, default='', db_index=True)
    # The external invigilator this link belongs to. With an e-mail set, the link
    # opens only after that address is typed, so a forwarded link is useless.
    guest_name = models.CharField(max_length=255, blank=True, default='')
    guest_email = models.CharField(max_length=255, blank=True, default='')
    # Last time the duty details were e-mailed to its invigilators.
    notified_at = models.DateTimeField(null=True, blank=True)
    # When the guest invigilator first and last opened their link (after the e-mail check).
    guest_opened_at = models.DateTimeField(null=True, blank=True)
    guest_seen_at = models.DateTimeField(null=True, blank=True)
    sheet_url = models.CharField(max_length=2000, blank=True, default='')
    sheet_tab = models.CharField(max_length=255, blank=True, default='')
    roster = models.JSONField(default=list, blank=True)
    pending_sheet_rows = models.JSONField(default=dict, blank=True)
    sheet_error = models.TextField(blank=True, default='')
    revision = models.UUIDField(default=uuid.uuid4)
    demo = models.BooleanField(default=False)
    enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['starts_at', 'room_number']
        constraints = [
            models.UniqueConstraint(fields=['session', 'occurrence_id', 'room_number'], name='unique_invigilation_shift_room'),
            models.CheckConstraint(condition=models.Q(ends_at__gt=models.F('starts_at')), name='invigilation_ends_after_start'),
        ]


class ExamInvigilationAudit(models.Model):
    shift = models.ForeignKey(ExamInvigilationShift, on_delete=models.CASCADE, related_name='audit')
    candidate_code = models.CharField(max_length=255)
    actor = models.ForeignKey('authentication.UserProfile', null=True, on_delete=models.SET_NULL)
    # Name typed by a guest invigilator (no account). Blank with no actor = the system.
    actor_label = models.CharField(max_length=255, blank=True, default='')
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class RoundResult(models.Model):
    """One round inside a participation. One imported tab can populate many rows."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    participation = models.ForeignKey(CandidateParticipation, on_delete=models.CASCADE, related_name='round_results')
    round_id = models.CharField(max_length=255, blank=True, default='', db_index=True)
    occurrence_id = models.CharField(max_length=255, blank=True, default='', db_index=True)
    round_name = models.CharField(max_length=255)
    exam_room = models.ForeignKey(ExamRoom, on_delete=models.SET_NULL, null=True, blank=True, related_name='assignments')
    room_name = models.CharField(max_length=500, blank=True, default='')
    eligibility = models.CharField(max_length=1000, blank=True, default='')
    sbd = models.CharField(max_length=255, blank=True, default='')
    exam_date = models.CharField(max_length=255, blank=True, default='')
    time_slot = models.CharField(max_length=255, blank=True, default='')
    mode = models.CharField(max_length=255, blank=True, default='')
    location = models.CharField(max_length=1000, blank=True, default='')
    link = models.CharField(max_length=2000, blank=True, default='')
    account = models.CharField(max_length=1000, blank=True, default='')
    password = models.CharField(max_length=1000, blank=True, default='')
    attendance = models.CharField(max_length=255, blank=True, default='')
    score = models.CharField(max_length=255, blank=True, default='')
    score_rate = models.CharField(max_length=255, blank=True, default='')
    rank = models.CharField(max_length=255, blank=True, default='')
    result = models.CharField(max_length=1000, blank=True, default='')
    note = models.TextField(blank=True, default='')
    raw_data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['participation', 'round_id', 'round_name', 'occurrence_id'], condition=~models.Q(occurrence_id=''), name='unique_round_occurrence_per_participation'),
            models.UniqueConstraint(fields=['participation', 'round_id', 'round_name', 'exam_date'], condition=models.Q(occurrence_id=''), name='unique_round_day_without_occurrence'),
        ]
        ordering = ['round_name']

    def __str__(self):
        return f"{self.participation} / {self.round_name}"


class LogNote(models.Model):
    # One immutable row per note. `key` is the entry identifier; `entity_key`
    # groups entries belonging to the same competition, session, candidate or class.
    key = models.CharField(max_length=255, primary_key=True)
    entity_key = models.CharField(max_length=255, db_index=True, default='')
    content = models.TextField()
    updated_by = models.CharField(max_length=255, blank=True, null=True)
    actor_email = models.EmailField(blank=True, null=True)
    actor_photo_url = models.CharField(max_length=1000, blank=True, null=True)
    system = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.key

class ExaminationSheet(models.Model):
    id = models.CharField(max_length=255, primary_key=True)
    name = models.CharField(max_length=255)
    url = models.CharField(max_length=1000)
    status = models.CharField(max_length=50, default='idle')
    session_id = models.CharField(max_length=255, blank=True, default='')
    sheet_tab = models.CharField(max_length=255, blank=True, default='')
    stage = models.CharField(max_length=100, blank=True, default='')
    automation_enabled = models.BooleanField(default=False)
    automation_start_date = models.DateField(null=True, blank=True)
    automation_end_date = models.DateField(null=True, blank=True)
    last_import_at = models.DateTimeField(null=True, blank=True)
    last_export_at = models.DateTimeField(null=True, blank=True)
    last_content_fingerprint = models.CharField(max_length=64, blank=True, default='')
    last_observed_fingerprint = models.CharField(max_length=80, blank=True, default='')
    change_detected_at = models.DateTimeField(null=True, blank=True)
    pending_manual_import = models.BooleanField(default=False)
    last_error = models.TextField(blank=True, default='')
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()
    created_by = models.CharField(max_length=255, blank=True, null=True)

    def __str__(self):
        return self.name


class ExaminationSheetPublication(models.Model):
    """One read-only Google Sheets publication workbook per academic year."""
    academic_year = models.CharField(max_length=20, unique=True, default='')
    spreadsheet_url = models.CharField(max_length=1000, blank=True, default='')
    enabled = models.BooleanField(default=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_status = models.CharField(max_length=30, default='idle')
    last_error = models.TextField(blank=True, default='')
    last_summary = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Google Sheets publication'
        verbose_name_plural = 'Google Sheets publications'

    def __str__(self):
        return self.spreadsheet_url or 'Google Sheets publication not configured'


class Blueprint(models.Model):
    """Reusable assessment blueprint. Slots only live in immutable versions."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=500)
    competition = models.ForeignKey(Competition, on_delete=models.SET_NULL, null=True, blank=True, related_name='blueprints')
    session = models.ForeignKey(ExamSession, on_delete=models.SET_NULL, null=True, blank=True, related_name='blueprints')
    round_name = models.CharField(max_length=255, blank=True, default='')
    subject = models.CharField(max_length=255, blank=True, default='')
    grade_or_category = models.CharField(max_length=255, blank=True, default='')
    language = models.CharField(max_length=50, default='Tiếng Việt')
    duration_minutes = models.PositiveIntegerField(default=60)
    metadata_schema = models.JSONField(default=dict, blank=True)
    description = models.TextField(blank=True, default='')
    created_by = models.CharField(max_length=255, blank=True, default='')
    updated_by = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return self.name


class BlueprintVersion(models.Model):
    STATUS_DRAFT = 'DRAFT'
    STATUS_LOCKED = 'LOCKED'
    STATUS_ARCHIVED = 'ARCHIVED'
    STATUS_CHOICES = [(STATUS_DRAFT, 'Bản nháp'), (STATUS_LOCKED, 'Đã khóa'), (STATUS_ARCHIVED, 'Lưu trữ')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    blueprint = models.ForeignKey(Blueprint, on_delete=models.CASCADE, related_name='versions')
    version_number = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    note = models.TextField(blank=True, default='')
    analysis = models.JSONField(default=dict, blank=True)
    created_by = models.CharField(max_length=255, blank=True, default='')
    locked_by = models.CharField(max_length=255, blank=True, default='')
    locked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-version_number']
        constraints = [models.UniqueConstraint(fields=['blueprint', 'version_number'], name='unique_blueprint_version_number')]

    def __str__(self):
        return f'{self.blueprint.name} v{self.version_number}'


class BlueprintSlot(models.Model):
    QUESTION_TYPES = [('single_choice', 'Trắc nghiệm một đáp án'), ('numeric_input', 'Điền đáp số')]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    version = models.ForeignKey(BlueprintVersion, on_delete=models.CASCADE, related_name='slots')
    position = models.PositiveIntegerField()
    question_type = models.CharField(max_length=40, choices=QUESTION_TYPES, default='single_choice')
    option_count = models.PositiveSmallIntegerField(default=4)
    score = models.DecimalField(max_digits=8, decimal_places=2, default=1)
    difficulty = models.CharField(max_length=20, choices=ExamQuestion.DIFFICULTIES if 'ExamQuestion' in globals() else [('EASY', 'Dễ'), ('MEDIUM', 'Trung bình'), ('HARD', 'Khó'), ('VERY_HARD', 'Rất khó')], default='MEDIUM')
    topic = models.CharField(max_length=255, blank=True, default='')
    knowledge_source = models.CharField(max_length=500, blank=True, default='')
    knowledge_requirements = models.TextField(blank=True, default='')
    prohibited_knowledge = models.TextField(blank=True, default='')
    assessment_intent = models.TextField(blank=True, default='')
    estimated_seconds = models.PositiveIntegerField(default=90)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['position']
        constraints = [models.UniqueConstraint(fields=['version', 'position'], name='unique_blueprint_slot_position')]


class ExamGenerationJob(models.Model):
    STATUS_CHOICES = [('QUEUED', 'Đang chờ'), ('GENERATING', 'Đang sinh'), ('COMPLETED', 'Hoàn thành'), ('FAILED', 'Lỗi')]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    paper = models.ForeignKey('ExamPaper', on_delete=models.CASCADE, related_name='generation_jobs')
    blueprint_version = models.ForeignKey(BlueprintVersion, on_delete=models.PROTECT, related_name='generation_jobs')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='QUEUED')
    message = models.CharField(max_length=500, blank=True, default='')
    partial_questions = models.JSONField(default=list, blank=True)
    generated_count = models.PositiveIntegerField(default=0)
    requested_by = models.CharField(max_length=255, blank=True, default='')
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class ExamPaper(models.Model):
    STATUS_DRAFT = 'DRAFT'
    STATUS_AI_REVIEW = 'AI_REVIEW'
    STATUS_STAFF_PRECHECK = 'STAFF_PRECHECK'
    STATUS_DRAFT_EXPORTED = 'DRAFT_EXPORTED'
    STATUS_PEER_REVIEW = 'PEER_REVIEW'
    STATUS_AWAITING_APPROVAL = 'AWAITING_APPROVAL'
    STATUS_APPROVED = 'APPROVED'
    STATUS_OFFICIAL = 'OFFICIAL'
    STATUS_BANKED = 'BANKED'
    STATUS_NEEDS_REVISION = 'NEEDS_REVISION'
    STATUS_ARCHIVED = 'ARCHIVED'
    STATUS_CHOICES = [
        (STATUS_DRAFT, 'Nháp'), (STATUS_AI_REVIEW, 'AI kiểm tra sơ bộ'),
        (STATUS_STAFF_PRECHECK, 'Chờ nhân viên kiểm tra'), (STATUS_DRAFT_EXPORTED, 'Chờ phản biện'),
        (STATUS_PEER_REVIEW, 'Đang phản biện'), (STATUS_AWAITING_APPROVAL, 'Chờ phê duyệt'),
        (STATUS_APPROVED, 'Đã phê duyệt'), (STATUS_OFFICIAL, 'Hoàn thành'),
        (STATUS_BANKED, 'Đã lưu ngân hàng'), (STATUS_NEEDS_REVISION, 'Cần chỉnh sửa'),
        (STATUS_ARCHIVED, 'Lưu trữ'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=500)
    competition = models.ForeignKey(Competition, on_delete=models.SET_NULL, null=True, blank=True, related_name='exam_papers')
    session = models.ForeignKey(ExamSession, on_delete=models.SET_NULL, null=True, blank=True, related_name='exam_papers')
    blueprint_version = models.ForeignKey(BlueprintVersion, on_delete=models.PROTECT, null=True, blank=True, related_name='exam_papers')
    subject = models.CharField(max_length=255, blank=True, default='')
    grade_or_category = models.CharField(max_length=255, blank=True, default='')
    language = models.CharField(max_length=50, default='Tiếng Việt')
    duration_minutes = models.PositiveIntegerField(default=60)
    total_questions = models.PositiveIntegerField(default=0)
    difficulty_distribution = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    description = models.TextField(blank=True, default='')
    ai_generation_status = models.CharField(max_length=30, blank=True, default='idle')
    ai_generation_message = models.CharField(max_length=500, blank=True, default='')
    quality_report = models.JSONField(default=dict, blank=True)
    workflow_log = models.JSONField(default=list, blank=True)
    ai_chat_history = models.JSONField(default=list, blank=True)
    draft_exported_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.CharField(max_length=255, blank=True, default='')
    official_exported_at = models.DateTimeField(null=True, blank=True)
    banked_at = models.DateTimeField(null=True, blank=True)
    created_by = models.CharField(max_length=255, blank=True, default='')
    updated_by = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return self.title


class ExamQuestion(models.Model):
    DIFFICULTIES = [('EASY', 'Dễ'), ('MEDIUM', 'Trung bình'), ('HARD', 'Khó'), ('VERY_HARD', 'Rất khó')]
    CHECK_STATUS = [('PENDING', 'Chưa kiểm tra'), ('PASSED', 'Đạt yêu cầu'), ('AI_FIXED', 'Đã được AI chỉnh sửa'), ('NEEDS_REVIEW', 'Cần người dùng kiểm tra'), ('WARNING', 'Có cảnh báo')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    paper = models.ForeignKey(ExamPaper, on_delete=models.CASCADE, related_name='questions')
    blueprint_slot = models.ForeignKey(BlueprintSlot, on_delete=models.PROTECT, null=True, blank=True, related_name='questions')
    question_type = models.CharField(max_length=40, default='single_choice')
    score = models.DecimalField(max_digits=8, decimal_places=2, default=1)
    slot_metadata = models.JSONField(default=dict, blank=True)
    order = models.PositiveIntegerField(default=1)
    content = models.TextField()
    choices = models.JSONField(default=list)  # Designed for future variable option counts; MVP validates A-D.
    correct_answer = models.CharField(max_length=10)
    explanation = models.TextField(blank=True, default='')
    difficulty = models.CharField(max_length=20, choices=DIFFICULTIES, default='MEDIUM')
    topic = models.CharField(max_length=255, blank=True, default='')
    check_status = models.CharField(max_length=30, choices=CHECK_STATUS, default='PENDING')
    warnings = models.JSONField(default=list, blank=True)
    ai_metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['order', 'created_at']
        constraints = [models.UniqueConstraint(fields=['paper', 'order'], name='unique_question_order_per_paper')]


class ExamReview(models.Model):
    SCOPE_QUESTION = 'QUESTION'
    SCOPE_PAPER = 'PAPER'
    SCOPE_CHOICES = [(SCOPE_QUESTION, 'Phản biện câu'), (SCOPE_PAPER, 'Phản biện đề')]
    VERDICT_PENDING = 'PENDING'
    VERDICT_PASSED = 'PASSED'
    VERDICT_REVISION_REQUIRED = 'REVISION_REQUIRED'
    VERDICT_CHOICES = [
        (VERDICT_PENDING, 'Chưa kết luận'), (VERDICT_PASSED, 'Đạt'),
        (VERDICT_REVISION_REQUIRED, 'Yêu cầu chỉnh sửa'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    paper = models.ForeignKey(ExamPaper, on_delete=models.CASCADE, related_name='human_reviews')
    question = models.ForeignKey(ExamQuestion, on_delete=models.CASCADE, null=True, blank=True, related_name='human_reviews')
    scope = models.CharField(max_length=20, choices=SCOPE_CHOICES)
    verdict = models.CharField(max_length=30, choices=VERDICT_CHOICES, default=VERDICT_PENDING)
    notes = models.TextField(blank=True, default='')
    checks = models.JSONField(default=dict, blank=True)
    reviewer = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']


class ExamSourceDocument(models.Model):
    SOURCE_TYPES = [('UPLOAD', 'Tệp tải lên'), ('PAPER', 'Đề trong kho'), ('SYLLABUS', 'Syllabus'), ('DESCRIPTION', 'Mô tả')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    paper = models.ForeignKey(ExamPaper, on_delete=models.CASCADE, related_name='sources')
    source_type = models.CharField(max_length=30, choices=SOURCE_TYPES)
    name = models.CharField(max_length=500)
    file = models.FileField(upload_to='exam-paper-sources/%Y/%m/', blank=True, null=True)
    referenced_paper = models.ForeignKey(ExamPaper, on_delete=models.SET_NULL, blank=True, null=True, related_name='used_as_source_by')
    extracted_text = models.TextField(blank=True, default='')
    metadata = models.JSONField(default=dict, blank=True)
    created_by = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)


class AiProviderConfig(models.Model):
    STATUS_UNKNOWN = 'UNKNOWN'
    STATUS_READY = 'READY'
    STATUS_EXHAUSTED = 'EXHAUSTED'
    STATUS_ERROR = 'ERROR'
    STATUS_CHOICES = [
        (STATUS_UNKNOWN, 'Chưa kiểm tra'), (STATUS_READY, 'Sẵn sàng'),
        (STATUS_EXHAUSTED, 'Đã hết hạn mức'), (STATUS_ERROR, 'Có lỗi'),
    ]

    name = models.CharField(max_length=255, default='Cấu hình AI 1')
    provider = models.CharField(max_length=100, default='openai', db_index=True)
    base_url = models.URLField(blank=True, default='https://api.openai.com/v1')
    api_key_encrypted = models.TextField(blank=True, default='')
    generation_model = models.CharField(max_length=255, blank=True, default='gpt-4.1-mini')
    review_model = models.CharField(max_length=255, blank=True, default='gpt-4.1-mini')
    temperature = models.FloatField(default=0.4)
    max_tokens = models.PositiveIntegerField(default=12000)
    timeout_seconds = models.PositiveIntegerField(default=120)
    max_retries = models.PositiveIntegerField(default=2)
    priority = models.PositiveIntegerField(default=1)
    is_enabled = models.BooleanField(default=True)
    health_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_UNKNOWN)
    last_error = models.TextField(blank=True, default='')
    last_failed_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    updated_by = models.CharField(max_length=255, blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['priority', 'id']


class AiUsageLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    paper = models.ForeignKey(ExamPaper, on_delete=models.SET_NULL, null=True, blank=True, related_name='ai_usage_logs')
    config = models.ForeignKey(AiProviderConfig, on_delete=models.SET_NULL, null=True, blank=True, related_name='usage_logs')
    user_email = models.CharField(max_length=255, blank=True, default='')
    task_type = models.CharField(max_length=100)
    provider = models.CharField(max_length=100, default='openai')
    model = models.CharField(max_length=255, blank=True, default='')
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    estimated_cost = models.DecimalField(max_digits=12, decimal_places=6, default=0)
    duration_ms = models.PositiveIntegerField(default=0)
    success = models.BooleanField(default=False)
    error_message = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)


class CompetitionLandingPage(models.Model):
    """Nội dung giới thiệu công khai của một cuộc thi trong mô-đun Khảo thí.

    Chỉ phần nội dung tiếp thị được lưu ở đây. Lịch thi, các vòng thi và số
    lượng thí sinh luôn được đọc trực tiếp từ dữ liệu khảo thí khi dựng trang,
    nên trang giới thiệu không bao giờ lệch với dữ liệu điều hành.
    """

    competition = models.OneToOneField(
        Competition, on_delete=models.CASCADE, related_name='landing_page'
    )
    slug = models.SlugField(max_length=120, unique=True)
    published = models.BooleanField(default=False)
    tagline = models.CharField(max_length=300, blank=True, default='')
    hero_description = models.TextField(blank=True, default='')
    hero_image_url = models.CharField(max_length=2000, blank=True, default='')
    about_title = models.CharField(max_length=300, blank=True, default='')
    about_body = models.TextField(blank=True, default='')
    registration_url = models.CharField(max_length=2000, blank=True, default='')
    registration_note = models.CharField(max_length=500, blank=True, default='')
    contact_email = models.CharField(max_length=255, blank=True, default='')
    contact_phone = models.CharField(max_length=100, blank=True, default='')
    contact_address = models.CharField(max_length=500, blank=True, default='')
    # Danh sách các khối nội dung tự do, mỗi khối là {"title", "description"}.
    highlights = models.JSONField(default=list, blank=True)
    prizes = models.JSONField(default=list, blank=True)
    faqs = models.JSONField(default=list, blank=True)
    organizers = models.JSONField(default=list, blank=True)
    updated_by = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['slug']

    def __str__(self):
        return f"{self.slug} · {self.competition_id}"


class LandingTemplate(models.Model):
    """Reusable layout and starter content for pages in the landing builder."""

    key = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=160)
    description = models.CharField(max_length=300, blank=True, default='')
    layout = models.CharField(max_length=40, default='olympiad')
    content = models.JSONField(default=dict)
    is_system = models.BooleanField(default=False)
    updated_by = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-is_system', 'name']


class LandingSite(models.Model):
    """Trang landing độc lập, chỉnh sửa bằng các khối nội dung có cấu trúc."""

    slug = models.SlugField(max_length=120, unique=True)
    title = models.CharField(max_length=300)
    template = models.CharField(max_length=40, default='olympiad')
    layout = models.CharField(max_length=40, default='olympiad')
    content = models.JSONField(default=dict)
    published = models.BooleanField(default=False)
    updated_by = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['title']


class LandingHubSettings(models.Model):
    """Editable copy for the public overview, separate from competition pages."""

    content = models.JSONField(default=dict)
    updated_by = models.CharField(max_length=255, blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)


class LandingLead(models.Model):
    site = models.ForeignKey(LandingSite, on_delete=models.CASCADE, related_name='leads')
    full_name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40)
    email = models.EmailField(blank=True, default='')
    school_city = models.CharField(max_length=300, blank=True, default='')
    message = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)


class SheetNameChange(models.Model):
    """Họ tên của thí sinh bị đổi trên Sheet, chờ xác nhận trên web (chốt 04/12/2026).

    ``sheet_profile`` giữ thông tin của dòng Sheet; xác nhận thì hồ sơ nhận các
    giá trị đó, không xác nhận thì web ghi lại tên cũ ra Sheet.
    """
    STATUS_CHOICES = [('pending', 'Chờ xác nhận'), ('confirmed', 'Đã xác nhận'), ('rejected', 'Không xác nhận'),
                      ('withdrawn', 'Sheet đã sửa lại')]
    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE, related_name='sheet_name_changes')
    session_id = models.CharField(max_length=255, blank=True, default='')
    sheet_tab = models.CharField(max_length=255, blank=True, default='')
    source_url = models.TextField(blank=True, default='')
    sheet_row = models.PositiveIntegerField(null=True, blank=True)
    old_name = models.CharField(max_length=255)
    new_name = models.CharField(max_length=255)
    sheet_profile = models.JSONField(default=dict)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    resolved_by = models.CharField(max_length=255, blank=True, default='')
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['candidate', 'session_id'], condition=models.Q(status='pending'),
                                    name='one_pending_sheet_name_change'),
        ]


class ContestNumber(models.Model):
    """SBD của học sinh cho các cuộc thi FermatTech trong một năm học (chốt 03/12/2026).

    Một học sinh một SBD cho mọi vòng, mọi cuộc thi FT của năm học;
    "FT" + 2 số cuối năm sinh + 4 số thứ tự đăng ký. Số thứ tự không cấp lại.
    """
    academic_year = models.CharField(max_length=20)
    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE, related_name='contest_numbers')
    sbd = models.CharField(max_length=20)
    sequence = models.PositiveIntegerField()
    birth_yy = models.CharField(max_length=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['academic_year', 'candidate'], name='unique_contest_number_candidate'),
            models.UniqueConstraint(fields=['academic_year', 'sequence'], name='unique_contest_number_sequence'),
        ]


class QuilgoSubmission(models.Model):
    """A Quilgo "Test Submitted" event sent by Zapier (chốt 05/12/2026).

    Matched to the candidate's exam result by e-mail (Quilgo restricted mode
    invites each candidate by e-mail), then by the grade in the test name and the
    name when siblings share a parent's e-mail (links made by name only match by
    name). Shows "đã nộp bài" on the invigilation page; a submission matched to
    one result writes its score there (quilgo.apply_score).
    """
    STATUS_MATCHED = 'matched'
    STATUS_AMBIGUOUS = 'ambiguous'
    STATUS_UNMATCHED = 'unmatched'
    STATUS_PRACTICE = 'practice'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    received_at = models.DateTimeField(auto_now_add=True, db_index=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    email = models.CharField(max_length=255, blank=True, default='', db_index=True)
    name = models.CharField(max_length=255, blank=True, default='')
    test_name = models.CharField(max_length=500, blank=True, default='')
    score = models.CharField(max_length=100, blank=True, default='')
    payload = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=20, default=STATUS_UNMATCHED)
    result = models.ForeignKey(RoundResult, null=True, blank=True, on_delete=models.SET_NULL, related_name='quilgo_submissions')
    candidate_codes = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['-received_at']


class SchoolLookupKey(models.Model):
    """Mã khóa để một trường (đối tác) tra cứu học sinh của nhóm trường đã đăng ký.

    Chỉ lưu bản băm; mã đầy đủ hiện một lần khi Khảo thí tạo hoặc đổi mã
    (trang /khaothi/thongtinthisinh, chốt 08/12/2026).
    """
    partner_id = models.CharField(max_length=255, unique=True)
    key_hash = models.CharField(max_length=128, db_index=True)
    key_hint = models.CharField(max_length=8, blank=True, default='')
    created_by = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class PracticeTestLink(models.Model):
    """Link bài thi thử riêng của một thí sinh trong một kỳ (chốt 10/12/2026).

    Khảo thí nạp ở Tra cứu thí sinh (Quilgo tạo mỗi em một link); trang
    /khaothi/thongtinthisinh hiện các link còn hạn trong phần tra cứu thông tin,
    giống hai nút "Làm bài thi thử" trong mail xác nhận.
    """
    participation = models.ForeignKey(CandidateParticipation, on_delete=models.CASCADE, related_name='practice_links')
    position = models.PositiveSmallIntegerField(default=1)
    title = models.CharField(max_length=255, blank=True, default='')
    url = models.URLField(max_length=1000)
    available_until = models.DateField(null=True, blank=True)
    available_until_time = models.TimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['position']
        constraints = [models.UniqueConstraint(fields=['participation', 'position'], name='unique_practice_link_position')]

    def __str__(self):
        return f'{self.participation} / thi thử {self.position}'


class CandidateLookupCorrection(models.Model):
    class State(models.TextChoices):
        PENDING = 'pending', 'Chờ duyệt'
        APPROVED = 'approved', 'Đã duyệt'
        REJECTED = 'rejected', 'Từ chối'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    participation = models.ForeignKey(CandidateParticipation, on_delete=models.CASCADE, related_name='lookup_corrections')
    field = models.CharField(max_length=24)
    previous_value = models.CharField(max_length=255, blank=True)
    proposed_value = models.TextField()
    state = models.CharField(max_length=12, choices=State.choices, default=State.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(blank=True, null=True)
    reviewed_by = models.EmailField(blank=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['participation', 'field'],
                                               condition=models.Q(state='pending'), name='one_pending_lookup_correction')]
