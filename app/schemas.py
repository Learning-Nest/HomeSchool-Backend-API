"""Pydantic request/response models (the API contract is generated from these: see scripts/export_contracts.py)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

Role = Literal["owner", "guardian", "educator"]
Rating = Literal["trying", "with_help", "independent"]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------- auth / me
class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    family_name: str | None = Field(default=None, max_length=120)
    timezone: str = "Asia/Kolkata"


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ForgotPasswordOut(BaseModel):
    status: Literal["ok"] = "ok"


class SmsResetStartIn(BaseModel):
    email: EmailStr
    phone: str = Field(pattern=r"^\+?[0-9]{8,15}$")  # must be the number verified for this account


class SmsResetStartOut(BaseModel):
    reset_id: uuid.UUID  # always returned, so the answer never shows whether the details matched
    expires_in: int
    dev_code: str | None = None  # local development and tests only (EXPOSE_DEV_OTP)


class SmsResetConfirmIn(BaseModel):
    reset_id: uuid.UUID
    code: str = Field(pattern=r"^\d{6}$")
    new_password: str = Field(min_length=10, max_length=128)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)  # the old password, or the emailed temporary one
    new_password: str = Field(min_length=10, max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str


class UserOut(Out):
    id: uuid.UUID
    email: str
    full_name: str
    platform_role: str | None = None


class MembershipOut(BaseModel):
    family_id: uuid.UUID
    family_name: str
    role: Role
    guardian_verified: bool


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserOut
    memberships: list[MembershipOut]
    temp_login: bool = False  # signed in with an emailed temporary password: only a password change is allowed


class MeOut(BaseModel):
    user: UserOut
    memberships: list[MembershipOut]
    pin_set: bool
    temp_login: bool = False


class PinSetIn(BaseModel):
    pin: str = Field(pattern=r"^\d{4,6}$")
    current_pin: str | None = Field(default=None, pattern=r"^\d{4,6}$")


class PinVerifyIn(BaseModel):
    pin: str = Field(pattern=r"^\d{4,6}$")


class PinResetIn(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    pin: str = Field(pattern=r"^\d{4,6}$")


class ElevationOut(BaseModel):
    elevation_token: str
    expires_in: int


# ---------------------------------------------------------------------------- families / consent
class FamilyOut(Out):
    id: uuid.UUID
    name: str
    timezone: str
    plan_mode: Literal["parent", "system"] = "parent"
    version: int


class GuardianStartIn(BaseModel):
    channel: Literal["sms", "email"] = "sms"  # email = send the code to the signed-in account's own email address
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9]{8,15}$")

    @model_validator(mode="after")
    def _phone_required_for_sms(self) -> GuardianStartIn:
        if self.channel == "sms" and not self.phone:
            raise ValueError("phone is required when channel is sms")
        return self


class GuardianStartOut(BaseModel):
    verification_id: uuid.UUID
    expires_in: int
    dev_code: str | None = None
    channel: Literal["sms", "email"] = "sms"
    destination_hint: str | None = None  # masked, e.g. "p***@gmail.com" or "******5678"


class GuardianConfirmIn(BaseModel):
    verification_id: uuid.UUID
    code: str = Field(pattern=r"^\d{6}$")
    declaration_accepted: bool
    notice_version: str


class ConsentIn(BaseModel):
    purpose: Literal["core_service", "media_capture", "ai_personalization", "product_analytics"]
    granted: bool
    notice_version: str


class ConsentOut(Out):
    purpose: str
    granted: bool
    notice_version: str
    recorded_at: datetime


# ---------------------------------------------------------------------------- children
class ChildIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=40)
    birth_year: int | None = Field(default=None, ge=2000, le=2100)
    level_code: str | None = Field(default=None, pattern=r"^L[1-5]$")
    board_code: str | None = Field(default=None, max_length=20)
    grade: str | None = Field(default=None, min_length=1, max_length=20)
    avatar: str = Field(default="star", max_length=30)
    interests: list[str] = Field(default_factory=list, max_length=12)
    goals: list[str] = Field(default_factory=list, max_length=10)


class ChildPatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=40)
    birth_year: int | None = Field(default=None, ge=2000, le=2100)
    level_code: str | None = Field(default=None, pattern=r"^L[1-5]$")
    board_code: str | None = Field(default=None, max_length=20)
    grade: str | None = Field(default=None, min_length=1, max_length=20)
    avatar: str | None = Field(default=None, max_length=30)
    interests: list[str] | None = Field(default=None, max_length=12)
    goals: list[str] | None = Field(default=None, max_length=10)
    version: int


class ChildOut(Out):
    id: uuid.UUID
    family_id: uuid.UUID
    display_name: str
    birth_year: int | None
    level_code: str | None
    board_code: str | None = None
    grade: str | None = None
    paused_until: date | None = None
    avatar: str
    interests: list[str]
    goals: list[str]
    version: int


class ChildSessionIn(BaseModel):
    device_id: str = Field(min_length=8, max_length=100)


class ChildSessionOut(BaseModel):
    child_token: str
    expires_at: datetime
    child: ChildOut


# ---------------------------------------------------------------------------- curriculum
class LevelOut(Out):
    code: str
    name: str
    indicative_age: str | None
    description: str | None


class SubjectOut(Out):
    code: str
    name: str
    display_order: int


class SkillOut(BaseModel):
    code: str
    subject_code: str
    level_code: str
    name: str
    prerequisites: list[str]


class ActivitySummary(Out):
    id: uuid.UUID
    slug: str
    title: str
    summary: str | None
    subject_code: str
    level_from: str
    level_to: str
    duration_min: int
    materials: list[str]
    interest_tags: list[str]
    version: int


class LibraryActivity(ActivitySummary):
    """An activity as the parent's Activity library shows it for one child: the catalogue fields plus what that
    child has already done with it."""

    times_done: int  # finished sessions (0 = never done)
    last_done_at: datetime | None
    planned_for: date | None  # the next day it is planned for this child, if any


class PlacementOut(Out):
    """Where an activity sits in a textbook: board, book and lesson."""

    board_code: str
    book_code: str
    book_title: str
    grade: str
    lesson_position: int
    lesson_title: str
    order: int = 0  # the activity's place inside that lesson


class ActivityDetail(ActivitySummary):
    skills: list[str]
    definition: dict[str, Any]
    placements: list[PlacementOut] = Field(default_factory=list)  # empty = board-neutral


# ---------------------------------------------------------------------------- planning
class PlanItemIn(BaseModel):
    activity_id: uuid.UUID
    scheduled_date: date
    position: int = Field(default=0, ge=0, le=1000)


class PlanItemPatch(BaseModel):
    scheduled_date: date | None = None
    position: int | None = Field(default=None, ge=0, le=1000)
    status: Literal["planned", "skipped"] | None = None
    version: int


class PlanItemOut(BaseModel):
    id: uuid.UUID
    child_id: uuid.UUID
    activity: ActivitySummary
    scheduled_date: date
    position: int
    status: str
    version: int
    # parent = planned by a parent, system = released by the daily engine, revision = "practice again"
    source: Literal["parent", "system", "revision"] = "parent"
    released_on: date | None = None
    book_code: str | None = None
    lesson_position: int | None = None
    lesson_title: str | None = None
    carry_over: bool = False  # still open from an earlier day


class PlanOut(BaseModel):
    child_id: uuid.UUID
    week_start: date
    items: list[PlanItemOut]


# ---------------------------------------------------------------------------- sessions
class SessionStartIn(BaseModel):
    child_id: uuid.UUID
    activity_id: uuid.UUID
    plan_item_id: uuid.UUID | None = None
    client_op_id: uuid.UUID


class AutosaveIn(BaseModel):
    answers: dict[str, Any] = Field(default_factory=dict)
    hints_used: int = Field(default=0, ge=0, le=1000)
    parent_assist: bool = False


class SubmitIn(AutosaveIn):
    duration_sec: int = Field(default=0, ge=0, le=86400)
    occurred_at: datetime | None = None
    # Every answer the child checked, in order, per step. Steps listed here are scored by the try that was right.
    tries: dict[str, list[Any]] = Field(default_factory=dict)


class ReviewIn(BaseModel):
    ratings: dict[str, Rating]
    parent_assist: bool | None = None


class SessionOut(BaseModel):
    id: uuid.UUID
    child_id: uuid.UUID
    activity: ActivitySummary
    activity_definition: dict[str, Any]
    status: str
    answers: dict[str, Any]
    hints_used: int
    parent_assist: bool
    duration_sec: int
    result: dict[str, Any] | None
    version: int


# ---------------------------------------------------------------------------- progress
class ObservationIn(BaseModel):
    skill_code: str
    rating: Rating
    note: str | None = Field(default=None, max_length=500)
    occurred_at: datetime | None = None


class BaselineItem(BaseModel):
    skill_code: str
    rating: Rating


class BaselineIn(BaseModel):
    ratings: list[BaselineItem] = Field(min_length=1, max_length=60)


class ConsentPurposeList(BaseModel):
    consents: list[ConsentOut]


class MasteryOut(BaseModel):
    skill_code: str
    skill_name: str
    subject_code: str
    level_code: str
    status: str
    score: float
    confidence: float
    evidence_count: int
    distinct_days: int
    last_evidence_at: datetime | None
    needs_revisit: bool


class ObservationOut(BaseModel):
    mastery: MasteryOut


class BaselineOut(BaseModel):
    recorded: list[str]
    skipped: list[str]


class SubjectProgress(BaseModel):
    subject_code: str
    subject_name: str
    progress_pct: int | None
    started: int
    total: int


class OverviewOut(BaseModel):
    child_id: uuid.UUID
    range_start: date
    range_end: date
    activities: int
    minutes: int
    independent_pct: int | None
    new_skills: int
    streak: int
    week_done: int
    week_planned: int
    subjects: list[SubjectProgress]


class RecommendationOut(BaseModel):
    activity: ActivitySummary
    score: float
    reason: str


class DashboardOut(BaseModel):
    overview: OverviewOut
    today: list[PlanItemOut]
    recommendations: list[RecommendationOut]


class AdminActivitySummary(ActivitySummary):
    status: str
    updated_at: datetime
    # Authorship and review. *_name fields are filled by the router (display names are not columns of activities).
    source: str = "bundle"
    created_at: datetime | None = None
    created_by: uuid.UUID | None = None
    created_by_name: str | None = None
    last_edited_by: uuid.UUID | None = None
    last_edited_by_name: str | None = None
    last_edited_at: datetime | None = None
    submitted_at: datetime | None = None
    reviewed_by: uuid.UUID | None = None
    reviewed_by_name: str | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = None
    last_validated_at: datetime | None = None
    is_validated: bool = False  # the current content passed validation (any later edit clears it)
    # The live assignment (open or submitted), if an admin handed this draft to an educator.
    assignment_id: uuid.UUID | None = None
    assigned_to: uuid.UUID | None = None
    assigned_to_name: str | None = None
    assignment_due: date | None = None


class AdminActivityDetail(AdminActivitySummary):
    skills: list[str]
    definition: dict[str, Any]


class AdminStats(BaseModel):
    users: int
    families: int
    activities_by_status: dict[str, int]
    skills: int


# ---------------------------------------------------------------------------- admin
class AdminStatusIn(BaseModel):
    status: Literal["draft", "in_review", "published", "archived"]
    note: str | None = Field(default=None, max_length=1000)  # why an activity was returned for changes


class AdminDefinitionIn(BaseModel):
    definition: dict[str, Any]


class BundleIn(BaseModel):
    version: str = Field(min_length=1, max_length=40)
    levels: list[dict[str, Any]] = Field(default_factory=list)
    boards: list[dict[str, Any]] = Field(default_factory=list)
    books: list[dict[str, Any]] = Field(default_factory=list)  # each with its `lessons`
    lesson_links: list[dict[str, Any]] = Field(default_factory=list)  # {activity: slug, book, lesson, order}
    subjects: list[dict[str, Any]] = Field(default_factory=list)
    interests: list[dict[str, Any]] = Field(default_factory=list)
    skills: list[dict[str, Any]] = Field(default_factory=list)
    activities: list[dict[str, Any]] = Field(default_factory=list)
    dry_run: bool = True
    auto_publish: bool = False

    @field_validator("version")
    @classmethod
    def _v(cls, v: str) -> str:
        return v.strip()


class BundleReport(BaseModel):
    dry_run: bool
    ok: bool
    problems: list[str]
    created: dict[str, int]
    updated: dict[str, int]
    unchanged: dict[str, int]


class HistoryItem(BaseModel):
    session_id: uuid.UUID
    activity_title: str
    subject_code: str
    submitted_at: datetime
    duration_sec: int
    score: float | None
    parent_assist: bool
    needs_review: list[str]


# ---------------------------------------------------------------------------- scrum board
ScrumCategory = Literal["content", "dev", "design", "other"]
ScrumStatus = Literal["backlog", "todo", "in_progress", "review", "done"]


class ScrumBootstrapIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ScrumMemberIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    is_admin: bool = False


class ScrumMemberOut(Out):
    id: uuid.UUID
    name: str
    is_admin: bool
    created_at: datetime


class ScrumMemberCreatedOut(BaseModel):
    """Returned once, at creation time only — the access code is never retrievable again."""

    member: ScrumMemberOut
    access_code: str


class ScrumWhoamiOut(Out):
    id: uuid.UUID
    name: str
    is_admin: bool


class ScrumTaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    category: ScrumCategory = "dev"
    status: ScrumStatus = "backlog"
    assignee_name: str | None = Field(default=None, max_length=120)
    sprint: str | None = Field(default=None, max_length=120)


class ScrumTaskPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    category: ScrumCategory | None = None
    status: ScrumStatus | None = None
    assignee_name: str | None = Field(default=None, max_length=120)
    sprint: str | None = Field(default=None, max_length=120)
    position: int | None = None


class ScrumTaskOut(Out):
    id: uuid.UUID
    title: str
    description: str | None
    category: ScrumCategory
    status: ScrumStatus
    assignee_name: str | None
    sprint: str | None
    position: int
    created_by_member_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------- educators, validation, images
class StaffMeOut(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    platform_role: str
    capabilities: list[str]


class ActivityDraftIn(BaseModel):
    definition: dict[str, Any]


class ValidateIn(BaseModel):
    definition: dict[str, Any]
    activity_id: uuid.UUID | None = None  # lets the check confirm the activity's own images exist


class ProblemOut(BaseModel):
    step: str | None = None  # the exercise id the message is about, when it names one
    message: str


class ValidationOut(BaseModel):
    ok: bool
    problems: list[ProblemOut]
    validated_at: datetime | None = None  # set when the result was recorded on a saved activity


class AssetOut(Out):
    id: uuid.UUID
    activity_id: uuid.UUID
    content_type: str
    bytes: int
    width: int
    height: int
    sha256: str
    created_at: datetime
    url: str | None = None  # short-lived preview link
    ai_generated: bool = False  # made with the AI picture generator


LibrarySearchMode = Literal["keyword"]  # "similar" (by meaning) can be added later without changing the endpoint


class LibraryPictureOut(BaseModel):
    id: uuid.UUID
    description: str
    style: str
    width: int
    height: int
    bytes: int
    uses: int
    created_at: datetime
    created_by_name: str | None = None
    url: str | None = None  # short-lived preview link
    score: float | None = None  # 0-1 for a search, null when just browsing; only comparable inside one search


class LibrarySearchOut(BaseModel):
    mode: LibrarySearchMode
    items: list[LibraryPictureOut]
    has_more: bool


class LibraryUseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    picture_id: uuid.UUID


AiImageStyle = Literal["storybook", "flat", "diagram", "sticker", "none"]
AiImageSize = Literal["1024x1024", "1536x1024", "1024x1536"]
AiImageQuality = Literal["low", "medium", "high"]


class AiImageGenerateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1, max_length=4000)
    style: AiImageStyle = "storybook"
    size: AiImageSize = "1024x1024"
    quality: AiImageQuality = "medium"
    n: int = Field(default=1, ge=1, le=2)
    avoid_text: bool = False  # true asks for no words in the picture; leave false for labelled diagrams

    @field_validator("description")
    @classmethod
    def _description_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Describe the picture you want.")
        return v


class AiGeneratedImage(BaseModel):
    mime_type: str
    b64_json: str  # the picture, base64 encoded


class AiImageGenerateOut(BaseModel):
    generation_id: uuid.UUID  # send it with the upload (?generation_id=) to keep a picture and mark it as AI-made
    images: list[AiGeneratedImage]
    remaining_today: int | None = None  # null when there is no daily limit


AssignmentStatus = Literal["open", "submitted", "completed", "cancelled"]


class AssignmentCreateIn(BaseModel):
    educator_id: uuid.UUID
    requirements: str = Field(min_length=1, max_length=4000)
    due_date: date | None = None

    @field_validator("requirements")
    @classmethod
    def _requirements_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Write what the educator needs to do.")
        return v


class AssignmentPatchIn(BaseModel):
    """Only the fields that are sent change; send due_date null to remove the date."""

    requirements: str | None = Field(default=None, min_length=1, max_length=4000)
    due_date: date | None = None

    @field_validator("requirements")
    @classmethod
    def _requirements_not_blank(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("Write what the educator needs to do.")
        return v.strip() if v is not None else v


class AssignmentOut(BaseModel):
    id: uuid.UUID
    activity_id: uuid.UUID
    activity_slug: str
    activity_title: str
    activity_status: str
    educator_id: uuid.UUID
    educator_name: str | None = None
    assigned_by: uuid.UUID | None = None
    assigned_by_name: str | None = None
    requirements: str
    due_date: date | None = None
    status: AssignmentStatus
    overdue: bool = False  # still with the educator (open) and past the due date
    # The reviewer's note when the activity was sent back; shown on the assignment so it is not missed.
    review_note: str | None = None
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None = None
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None


class AssignmentCreateOut(BaseModel):
    assignment: AssignmentOut
    email_sent: bool


class AssignmentBulkIn(BaseModel):
    """One brief and one due date for many drafts, all going to one educator."""

    activity_ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)
    educator_id: uuid.UUID
    requirements: str = Field(min_length=1, max_length=4000)
    due_date: date | None = None

    @field_validator("requirements")
    @classmethod
    def _requirements_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Write what the educator needs to do.")
        return v


class AssignmentSkipped(BaseModel):
    activity_id: uuid.UUID
    title: str | None = None
    reason: str  # not_found | not_draft | already_assigned


class AssignmentBulkOut(BaseModel):
    assigned: int  # activities handed over (and counted in the one email)
    skipped: list[AssignmentSkipped]
    email_sent: bool  # false when nothing was assigned or the email could not be sent


class EducatorOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    active: bool
    platform_role: str
    created_at: datetime
    activities: int
    drafts: int
    in_review: int
    published: int
    submissions: int
    returned: int
    last_active_at: datetime | None
    # true until the person has signed in with a password of their own (a never-used invitation can be resent)
    invite_pending: bool = False


class EducatorCreateIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)


class EducatorCreateOut(BaseModel):
    educator: EducatorOut
    existing_account: bool  # true when a parent account was upgraded (its password is unchanged)
    email_sent: bool


class EducatorInviteOut(BaseModel):
    educator: EducatorOut
    email_sent: bool


class EducatorPatchIn(BaseModel):
    active: bool


class ActivityEventOut(BaseModel):
    id: uuid.UUID
    at: datetime
    action: str
    actor_id: uuid.UUID | None
    actor_name: str | None
    activity_id: uuid.UUID
    activity_slug: str
    activity_title: str
    version: int | None
    status_from: str | None
    status_to: str | None
    detail: dict[str, Any]


class EducatorActivityOut(BaseModel):
    educator: EducatorOut
    activities: list[AdminActivitySummary]
    events: list[ActivityEventOut]


# ---------------------------------------------------------------------------- boards, textbooks, progress
class BoardOut(Out):
    code: str
    name: str


class BookOut(Out):
    code: str
    board_code: str
    grade: str
    subject_code: str
    title: str
    publisher: str | None
    edition_year: int | None
    level_code: str | None
    lesson_count: int


class LessonOut(BaseModel):
    position: int
    label: str | None
    title: str
    activity_count: int  # published activities linked to the lesson


class BookDetail(BookOut):
    lessons: list[LessonOut]


class PathActivityOut(BaseModel):
    id: uuid.UUID
    slug: str
    title: str
    duration_min: int
    status: Literal["not_started", "attempted", "passed"]  # attempted = finished but below the pass score
    best_score: float | None
    locked: bool  # true while the lesson is not unlocked (soft lock: parents can still plan it)


class PathLessonOut(BaseModel):
    position: int
    label: str | None
    title: str
    state: Literal["locked", "open", "complete"]
    activity_count: int
    activities: list[PathActivityOut]  # a child never receives the activities of a locked lesson


class BookPathOut(BaseModel):
    book: BookOut
    unlocked_through: int
    pass_score: float
    next_lesson_position: int | None  # the next lesson (with activities) a parent could unlock
    can_unlock_next: bool  # every unlocked lesson is complete and there is a next lesson
    lessons: list[PathLessonOut]


class ChildBookOut(BaseModel):
    book: BookOut
    unlocked_through: int
    lessons_total: int
    lessons_complete: int
    can_unlock_next: bool


class UnlockNextIn(BaseModel):
    force: bool = False  # skip ahead even though the unlocked lessons are not finished (the parent taught it)


class NextUpOut(ActivitySummary):
    """An activity a child can do now, in textbook order."""

    book_code: str
    lesson_position: int
    lesson_title: str
    status: Literal["not_started", "attempted"]


class LessonRef(BaseModel):
    book: str = Field(min_length=1, max_length=60)
    lesson: int = Field(gt=0)
    order: int = Field(default=0, ge=0, le=100000)


class ActivityLessonsIn(BaseModel):
    lessons: list[LessonRef] = Field(max_length=20)


# ---------------------------------------------------------------------------- daily release (system-assigned activities)
DailyReason = Literal[
    "released",
    "already_released_today",
    "below_threshold",
    "too_many_open",
    "no_content",
    "paused",
    "not_a_school_day",
    "no_books",
    "not_system_mode",
    "subscription_required",
]


class DailyProgressOut(BaseModel):
    """How far the child is through the most recently released set, and what the next release needs."""

    set_released_on: date | None
    done: int
    total: int
    ratio: float
    threshold: float
    more_needed: int  # activities still to finish before the next set can be released (0 = ready)
    open_items: int


class DailyStatusOut(BaseModel):
    child_id: uuid.UUID
    plan_mode: Literal["parent", "system"]
    paused_until: date | None
    progress: DailyProgressOut


class DailySyncOut(DailyStatusOut):
    released: list[PlanItemOut]
    reason: DailyReason


class PauseIn(BaseModel):
    paused_until: date | None = None  # null resumes the daily release


# ---------------------------------------------------------------------------- results and practice
ResultGroupBy = Literal["subject", "week", "subject_week", "month", "lesson", "skill"]
ResultStatus = Literal["passed", "attempted", "unscored", "waiting_review"]


class ResultBucket(BaseModel):
    key: str
    label: str
    subject_code: str | None = None
    week_start: date | None = None
    month: str | None = None  # YYYY-MM
    book_code: str | None = None
    lesson_position: int | None = None
    skill_code: str | None = None
    activities: int  # distinct activities finished in the bucket
    attempts: int
    scored_activities: int
    avg_best_score: float | None  # mean of each activity's best score (practising again raises it)
    avg_latest_score: float | None
    minutes: int
    independent_pct: int | None
    hints_used: int
    waiting_review: int
    needs_attention: int  # activities whose best score is under the pass mark
    previous_score: float | None  # avg_best_score of the previous bucket of the same kind, for the trend
    trend: Literal["up", "flat", "down"] | None


class ResultSummaryOut(BaseModel):
    child_id: uuid.UUID
    group_by: ResultGroupBy
    range_start: date
    range_end: date
    pass_score: float
    strong_score: float
    buckets: list[ResultBucket]


class ResultActivityOut(BaseModel):
    activity: ActivitySummary
    attempts: int
    first_score: float | None
    latest_score: float | None
    best_score: float | None
    last_done_at: datetime
    status: ResultStatus
    needs_attention: bool
    waiting_review: int
    book_code: str | None = None
    lesson_position: int | None = None
    last_session_id: uuid.UUID


class AttemptOut(BaseModel):
    session_id: uuid.UUID
    submitted_at: datetime
    score: float | None
    reviewed_score: float | None
    duration_sec: int
    hints_used: int
    parent_assist: bool
    needs_review: list[str]


class ActivityAttemptsOut(BaseModel):
    activity: ActivitySummary
    first_score: float | None
    latest_score: float | None
    best_score: float | None
    attempts: list[AttemptOut]  # newest first


class ExerciseResultOut(BaseModel):
    id: str
    type: str
    prompt: str | None
    scored: bool
    score: float | None
    correct: bool | None
    answer: Any | None
    correct_answer: Any | None  # parent token only; null for a child token
    feedback: str | None
    skills: list[str]
    needs_review: bool
    rating: str | None  # the parent's rating (trying | with_help | independent) once reviewed


class AttemptDetailOut(BaseModel):
    session_id: uuid.UUID
    activity: ActivitySummary
    submitted_at: datetime | None
    score: float | None
    reviewed_score: float | None
    duration_sec: int
    hints_used: int
    parent_assist: bool
    exercises: list[ExerciseResultOut]


class PracticeIn(BaseModel):
    activity_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)
    scheduled_date: date | None = None  # default today (family time zone)


class PracticeSkipped(BaseModel):
    activity_id: uuid.UUID
    reason: Literal["not_published", "cooldown", "already_open", "cap_reached", "not_allowed", "daily_limit"]


class PracticeOut(BaseModel):
    items: list[PlanItemOut]
    skipped: list[PracticeSkipped]


class PracticeSuggestionOut(BaseModel):
    activity: ActivitySummary
    reason: Literal["below_pass_mark", "weak_skill", "same_lesson"]
    best_score: float | None
    open_in_plan: bool


# ---------------------------------------------------------------------------- release settings and coverage (admin)
class ReleasePolicyIn(BaseModel):
    release_threshold: float = Field(default=0.70, gt=0, le=1)
    set_minutes: int = Field(default=45, ge=5, le=600)
    set_max_activities: int = Field(default=5, ge=1, le=30)
    max_open_items: int = Field(default=10, ge=1, le=100)
    school_days: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5, 6, 7], min_length=1, max_length=7)
    strong_score: float = Field(default=0.85, gt=0, le=1)
    revision_open_cap: int = Field(default=5, ge=0, le=50)
    revision_cooldown_days: int = Field(default=1, ge=0, le=60)
    child_daily_practice_limit: int = Field(default=3, ge=0, le=20)
    one_set_per_day: bool = True  # off: the next set comes as soon as the threshold is met, also on the same day

    @field_validator("school_days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if any(d < 1 or d > 7 for d in v):
            raise ValueError("school_days are ISO weekdays 1 (Monday) to 7 (Sunday)")
        return sorted(set(v))


class ReleasePolicyOut(ReleasePolicyIn):
    scope_board: str = ""
    scope_grade: str = ""
    updated_at: datetime | None = None


class ReleasePolicyKey(BaseModel):
    board: str = Field(default="", max_length=20)
    grade: str = Field(default="", max_length=20)


class CoverageLessonOut(BaseModel):
    position: int
    title: str
    published_activities: int
    minutes: int


class CoverageBookOut(BaseModel):
    code: str
    board_code: str
    grade: str
    subject_code: str
    title: str
    lessons: int
    lessons_with_activities: int
    lessons_below_target: int
    published_activities: int
    minutes: int
    days_of_content: int  # at the default pace (the set size of the effective policy), counting every school day
    weak_lessons: list[CoverageLessonOut]  # lessons with fewer than the target (first 10)


class CoverageOut(BaseModel):
    target_per_lesson: int
    books: list[CoverageBookOut]


class ReleasePreviewIn(BaseModel):
    board_code: str = Field(max_length=20)
    grade: str = Field(min_length=1, max_length=20)
    days: int = Field(default=5, ge=1, le=30)


class ReleasePreviewActivity(BaseModel):
    slug: str
    title: str
    book_code: str
    lesson_position: int
    order: int
    duration_min: int


class ReleasePreviewDay(BaseModel):
    day: int
    activities: list[ReleasePreviewActivity]
    minutes: int


class ReleasePreviewOut(BaseModel):
    board_code: str
    grade: str
    books: list[str]
    days: list[ReleasePreviewDay]
    remaining_activities: int


# ---------------------------------------------------------------------------- billing
AccessState = Literal["active", "trial", "comp", "grace", "view_only"]


class BillingStatusOut(BaseModel):
    family_id: uuid.UUID  # the app passes this to Google Play as the obfuscated account id
    enforced: bool
    state: AccessState
    can_use: bool
    access_ends_at: datetime | None = None
    grace_ends_at: datetime | None = None
    trial_eligible: bool
    trial_days: int
    product_id: str
    base_plan_id: str | None = None  # of the running paid plan; changing to another one is a plan switch in Play
    max_children: int


class PlayVerifyIn(BaseModel):
    family_id: uuid.UUID
    purchase_token: str = Field(min_length=10, max_length=2000)


class PlayPushMessage(BaseModel):
    data: str = Field(default="", max_length=20000)


class PlayPushIn(BaseModel):
    message: PlayPushMessage
