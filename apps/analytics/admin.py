from django.contrib import admin

from .models import (
    ActorSentimentAssessment, Alert, AlertRule, Author, BrowserPushSubscription,
    Camp, Category, Coalition, DailyBrief, DailyBriefIssue, DailyBriefRun,
    GovernmentProgram, Issue, IssueLabel, IssueMergeHistory, LabelCorrection,
    Mention, NotificationDelivery, PoliticalActor, PoliticalIssue, ResponseAction,
    SubCategory,
)

admin.site.register(Coalition)
admin.site.register(PoliticalIssue)


@admin.register(Mention)
class MentionAdmin(admin.ModelAdmin):
    """Provenance first, legacy flags out of sight.

    The default listing showed every field, including `is_scraped` — a column that is
    `FALSE` for the entire pre-0025 corpus and is no longer read by any report. Next to
    real columns it reads as a fact about the row, when it is really an artefact of an
    earlier design. The provenance fields that *are* maintained are shown instead, so
    the admin answers "where did this come from?" rather than inviting the reader to
    trust a column nothing writes.

    `is_scraped` is still filterable, because an operator debugging an old row may
    legitimately need it. It is simply not presented as the summary of the row.
    """

    list_display = (
        "id", "platform", "author_handle", "collector", "collected_at",
        "has_payload", "sentiment", "posted_at",
    )
    list_filter = ("platform", "collector", "sentiment", "is_scraped")
    search_fields = ("author_handle", "content_snippet", "source_url", "external_id")
    # `payload_checksum` is a copy of a value held in the payload table; `source_identity`
    # is derived and can be recomputed. Both are useful to read and misleading to edit by
    # hand, so they are read-only here.
    #
    # The location trio belongs to the same category for a different reason:
    # `analytics.location` is the single writer that keeps province, regency, score and
    # note consistent with each other. Editing one of them by hand produces a row whose
    # note describes a place it no longer points at. An analyst who needs to overrule
    # the matcher sets `location_source = manual` through `location.apply`, which writes
    # all of it at once.
    readonly_fields = (
        "source_identity", "payload_checksum",
        "location_source", "location_confidence", "location_note",
    )
    list_select_related = ("platform",)
    date_hierarchy = "posted_at"

    @admin.display(boolean=True, description="Muatan tersimpan")
    def has_payload(self, obj):
        """Whether the raw payload exists, which is what makes the checksum checkable."""
        return bool(obj.payload_checksum)


@admin.register(AlertRule)
class AlertRuleAdmin(admin.ModelAdmin):
    list_display = ("name", "project", "condition_type", "channel", "is_active")
    list_filter = ("project", "condition_type", "channel", "is_active")


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ("title", "project", "severity", "status", "triggered_at")
    list_filter = ("project", "severity", "status")
    list_select_related = ("project", "rule")
admin.site.register(Author)
admin.site.register(Category)
admin.site.register(SubCategory)
admin.site.register(Issue)
admin.site.register(IssueLabel)
admin.site.register(IssueMergeHistory)


@admin.register(LabelCorrection)
class LabelCorrectionAdmin(admin.ModelAdmin):
    """Correction history is an audit record — read-only in the admin."""

    list_display = ("mention", "field", "old_value", "new_value", "corrected_by", "corrected_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

admin.site.register(Camp)
admin.site.register(PoliticalActor)
admin.site.register(ActorSentimentAssessment)
admin.site.register(GovernmentProgram)
admin.site.register(ResponseAction)
admin.site.register(DailyBriefRun)


@admin.register(DailyBrief)
class DailyBriefAdmin(admin.ModelAdmin):
    list_display = ("brief_date", "project", "status", "finalized_by", "finalized_at")

    def has_change_permission(self, request, obj=None):
        # A finalized brief is a locked snapshot of what leadership read (FR-30.4).
        if obj is not None and obj.is_locked:
            return False
        return super().has_change_permission(request, obj)


admin.site.register(DailyBriefIssue)


@admin.register(BrowserPushSubscription)
class BrowserPushSubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "project", "is_active", "updated_at")
    list_filter = ("project", "is_active")
    readonly_fields = ("endpoint", "p256dh", "auth", "created_at", "updated_at")


@admin.register(NotificationDelivery)
class NotificationDeliveryAdmin(admin.ModelAdmin):
    list_display = ("subject", "project", "channel", "status", "created_at")
    list_filter = ("project", "channel", "status")
    readonly_fields = (
        "project", "kind", "channel", "subject", "recipients", "status",
        "detail", "alert", "brief", "created_at",
    )

    def has_add_permission(self, request):
        return False
