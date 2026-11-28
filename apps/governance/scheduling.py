"""Cadence scheduler (REQ-SC-01, REQ-SC-02, REQ-SC-05) and the collection kill switch
(REQ-LC-03).

The platform can be deployed and still not monitor anything: collection, alerting, brief
generation and CIB detection were all management commands waiting for a human. This runs
them on a per-project cadence.

Deliberately a database-backed loop rather than Celery/Redis. The job set is small and
fixed, the cadences are minutes not milliseconds, and Postgres already gives us exactly
the primitive a scheduler needs — ``SELECT ... FOR UPDATE SKIP LOCKED`` — so two
scheduler replicas cannot run the same job twice. Adding a broker would add an operational
component and a failure mode without adding a capability.
"""
import logging
import os
import socket

from django.db import models, transaction
from django.utils import timezone

from .models import ManualCollectionRequest, ScheduledJob
from .services import record_audit_entry

logger = logging.getLogger(__name__)

COLLECTION_ENABLED_KEY = "collection.enabled"

# A dead upstream (expired token, network partition) must not be retried every cadence
# forever: that burns Apify quota, floods the log, and fixes nothing. Back off
# geometrically, but keep checking often enough to notice recovery within the hour.
BACKOFF_FACTOR = 2
MAX_BACKOFF_MINUTES = 60

# F-06. How long a scheduler claims a job for before another replica may take it.
#
# Longer than the worst case, not the average: a collection cycle that touches Apify
# and then crawls comments can run for several minutes (docker-compose.yml budgets
# four for the collection container). A lease shorter than the worst case is worse
# than no lease at all — it would hand a still-running job to a second worker and pay
# Apify twice, which is the exact cost this feature exists to avoid.
#
# The trade-off on the other side is recovery time: a worker killed mid-job leaves
# the source blocked until this expires. Fifteen minutes is short enough that an
# operator notices nothing, and long enough that it never fires under load.
JOB_LEASE_MINUTES = 15


def _lease_holder():
    """`hostname:pid` — enough to find the machine, not enough to identify a person.

    Deliberately not a username: the scheduler runs as a service, and a lease naming
    whoever deployed it would be a fact about the deploy rather than about the run.
    """
    return f"{socket.gethostname()}:{os.getpid()}"



def collection_enabled():
    """REQ-LC-03. Default on — a platform that stops collecting because a setting was
    never written would be a silent outage."""
    from .runtime import get_setting

    return (get_setting(COLLECTION_ENABLED_KEY) or "1").strip().lower() not in {
        "0", "false", "no", "off",
    }


def set_collection_enabled(enabled, actor):
    """Halt or resume all collection, platform-wide.

    Audited on purpose: stopping collection for an entire institution — or quietly
    restarting it — is exactly the kind of act that needs a name and a timestamp on it.
    """
    from .runtime import set_setting

    set_setting(COLLECTION_ENABLED_KEY, "1" if enabled else "0", updated_by=actor)
    record_audit_entry(
        actor_label=actor,
        action=("Mengaktifkan kembali koleksi data" if enabled else "Menghentikan koleksi data (kill switch)"),
        target="collection.enabled",
    )


# --- job handlers -----------------------------------------------------------------
# Each takes a Project and returns a short human-readable detail string. Anything raised
# is caught by the runner and recorded against the job.

def _run_collect(project):
    from . import apify, orchestrator

    token = apify.get_active_token(project)
    runs = orchestrator.run_news_collection(project)
    if token:
        runs += orchestrator.run_apify_collection(project, token)
    items = sum(r.items_found for r in runs)
    return f"{len(runs)} sumber, {items} item"


def _run_evaluate_alerts(project):
    from apps.analytics import alerting

    triggered = alerting.evaluate_rules(project)
    return f"{len(triggered)} peringatan baru"


def _run_detect_coordination(project):
    from apps.analytics.models import PoliticalIssue
    from apps.coordination import detection

    flagged = 0
    for issue in PoliticalIssue.objects.filter(
        project=project, status=PoliticalIssue.STATUS_ACTIVE
    ):
        flagged += len(detection.detect(project, issue))
    return f"{flagged} klaster ditandai untuk tinjauan"


def _run_generate_brief(project):
    from apps.analytics import briefs

    brief_date = timezone.localdate() - timezone.timedelta(days=1)
    brief = briefs.generate(project, brief_date, triggered_by="Penjadwal")
    # Never auto-finalized: a scheduled brief is still a draft awaiting human review
    # (FR-30.2). The scheduler produces the draft; it does not speak for the institution.
    return f"Draf brief {brief_date} — {brief.issues.count()} isu"


def _run_purge_retention(project):
    from . import retention

    result = retention.purge(project, actor="Penjadwal")
    return f"{result['deleted']} dihapus, {result['protected']} dilindungi"


def _run_enrich_authors(project):
    from apps.analytics import authors

    result = authors.enrich(project)
    return f"{result['linked']} sebutan ditautkan, {result['scored']} penulis dinilai"


def _run_send_brief(project):
    from apps.analytics import notifications
    from apps.analytics.models import DailyBrief

    brief_date = timezone.localdate() - timezone.timedelta(days=1)
    brief = DailyBrief.objects.filter(
        project=project, brief_date=brief_date, status=DailyBrief.STATUS_FINAL
    ).first()
    if brief is None:
        return f"Belum ada brief final untuk {brief_date} — menunggu tinjauan manusia"
    # A finalized brief is distributed exactly once; the cadence just keeps
    # checking until a human finalizes it.
    if notifications.brief_already_sent(brief):
        return f"Brief {brief_date} sudah terdistribusi"
    delivery = notifications.send_brief(brief)
    return f"Brief {brief_date}: {delivery.get_status_display().lower()} — {delivery.detail}"


def _run_analyse_threads(project):
    """Recompute thread-level comment intelligence.

    Scheduled rather than done per comment: divergence and opinion shift are
    properties of a whole conversation, and a conversation is not finished when
    its first reply lands.
    """
    from apps.analytics import comment_intel

    scored = comment_intel.backfill(project)
    threads = comment_intel.recompute_threads(project)
    return f"{scored} komentar dinilai, {threads} diskusi dianalisis"


def _run_score_escalation(project):
    from apps.analytics import escalation

    assessments = escalation.assess_project(project)
    tiers = {}
    for assessment in assessments:
        tiers[assessment.tier] = tiers.get(assessment.tier, 0) + 1
    if not assessments:
        return "Tidak ada insiden terbuka untuk dinilai"
    summary = ", ".join(
        f"{count} {dict(assessment.TIER_CHOICES)[tier].lower()}"
        for tier, count in sorted(tiers.items())
    )
    return f"{len(assessments)} insiden dinilai — {summary}"


HANDLERS = {
    ScheduledJob.JOB_COLLECT: _run_collect,
    ScheduledJob.JOB_EVALUATE_ALERTS: _run_evaluate_alerts,
    ScheduledJob.JOB_DETECT_COORDINATION: _run_detect_coordination,
    ScheduledJob.JOB_GENERATE_BRIEF: _run_generate_brief,
    ScheduledJob.JOB_PURGE_RETENTION: _run_purge_retention,
    ScheduledJob.JOB_ENRICH_AUTHORS: _run_enrich_authors,
    ScheduledJob.JOB_SEND_BRIEF: _run_send_brief,
    ScheduledJob.JOB_ANALYSE_THREADS: _run_analyse_threads,
    ScheduledJob.JOB_SCORE_ESCALATION: _run_score_escalation,
}

# Jobs the kill switch stops. Halting collection must not also blind the analysts:
# alerting and briefs run over data already held, and that is what people need most
# during the incident that made someone hit the switch.
COLLECTION_JOBS = {ScheduledJob.JOB_COLLECT}


def _execute_manual_collection(request):
    """Execute a claimed UI request in the scheduler process."""
    from . import apify, orchestrator

    if not collection_enabled():
        request.status = ManualCollectionRequest.STATUS_SKIPPED
        request.detail = "Koleksi sedang dihentikan oleh kill switch."
        runs = []
    elif request.collection_type == ManualCollectionRequest.TYPE_NEWS:
        runs = orchestrator.run_news_collection(request.project)
        if not runs:
            request.status = ManualCollectionRequest.STATUS_FAILED
            request.detail = "Tidak ada domain berita dan kata kunci aktif yang dapat diproses."
    elif request.collection_type == ManualCollectionRequest.TYPE_SOCIAL:
        token = apify.get_active_token(request.project)
        if not token:
            request.status = ManualCollectionRequest.STATUS_FAILED
            request.detail = (
                "Token Apify proyek maupun fallback environment belum tersedia."
            )
            runs = []
        else:
            runs = orchestrator.run_apify_collection(
                request.project,
                token,
                start_date=request.history_start_date,
                end_date=request.history_end_date,
                max_results=request.max_results_per_platform,
            )
            if not runs:
                request.status = ManualCollectionRequest.STATUS_FAILED
                request.detail = "Tidak ada integrasi social media dan kata kunci aktif yang dapat diproses."
    else:
        runs = []
        request.status = ManualCollectionRequest.STATUS_FAILED
        request.detail = "Jenis koleksi tidak dikenal."

    if runs:
        request.items_found = sum(run.items_found for run in runs)
        request.sources_processed = len(runs)
        failures = [run for run in runs if run.status == run.STATUS_FAILED]
        skipped = [run for run in runs if run.status == run.STATUS_SKIPPED]
        if failures:
            request.status = ManualCollectionRequest.STATUS_FAILED
            request.detail = (
                f"{len(failures)} dari {len(runs)} sumber gagal. "
                + "; ".join(f"{run.source}: {run.error}" for run in failures)
            )[:500]
        elif len(skipped) == len(runs):
            request.status = ManualCollectionRequest.STATUS_SKIPPED
            request.detail = "Semua sumber dilewati karena koleksi lain masih berjalan."
        else:
            request.status = ManualCollectionRequest.STATUS_COMPLETED
            request.detail = f"{len(runs)} sumber selesai, {request.items_found} item baru."

    request.finished_at = timezone.now()
    request.save(update_fields=[
        "status", "items_found", "sources_processed", "detail", "finished_at",
    ])
    return request


def run_pending_manual_collections(limit=1):
    """Claim and execute queued UI requests without holding a DB lock while crawling."""
    processed = []
    for _ in range(limit):
        with transaction.atomic():
            request = (
                ManualCollectionRequest.objects.select_for_update(skip_locked=True)
                .filter(status=ManualCollectionRequest.STATUS_QUEUED)
                .select_related("project")
                .order_by("requested_at")
                .first()
            )
            if request is None:
                break
            request.status = ManualCollectionRequest.STATUS_RUNNING
            request.started_at = timezone.now()
            request.detail = "Worker mulai memproses koleksi."
            request.save(update_fields=["status", "started_at", "detail"])

        try:
            processed.append(_execute_manual_collection(request))
        except Exception as exc:
            logger.exception("Koleksi manual gagal: %s", request.pk)
            request.status = ManualCollectionRequest.STATUS_FAILED
            request.detail = str(exc)[:500]
            request.finished_at = timezone.now()
            request.save(update_fields=["status", "detail", "finished_at"])
            processed.append(request)
    return processed


def due_jobs(now=None):
    """Jobs whose time has come and that nobody currently holds.

    The lease condition is what makes a crashed worker recoverable. Without it, a
    job interrupted mid-run keeps `next_run_at` in the past forever — it is due, it
    is picked up, and it is run again while the original worker may still be alive.
    With it, the row itself records who holds the job and until when, so the next
    scheduler can tell "still running" from "abandoned".
    """
    now = now or timezone.now()
    return (
        ScheduledJob.objects.filter(enabled=True, next_run_at__lte=now)
        .filter(models.Q(leased_until__isnull=True) | models.Q(leased_until__lt=now))
        .select_related("project")
    )


def _reschedule(job, now, failed):
    """Set the next run.

    Always forward from *now*, never by adding cadences to the missed slot. If the
    scheduler was down for a day, a 15-minute job is 96 windows overdue; replaying them
    would fire 96 collection runs at once — a self-inflicted stampede against Apify and
    96 duplicate briefs. Run once, then resume the normal cadence.
    """
    minutes = job.cadence_minutes
    if failed:
        minutes = min(
            job.cadence_minutes * (BACKOFF_FACTOR ** job.consecutive_failures),
            MAX_BACKOFF_MINUTES,
        )
    job.next_run_at = now + timezone.timedelta(minutes=minutes)


def run_job(job):
    """Execute one job, recording the outcome on the job itself.

    Never raises: a single broken job must not take down the scheduler loop and with it
    every other project's monitoring.

    The lease is taken before the handler and released in a `finally`, because there
    are three ways out of this function — success, handler exception, and the kill
    switch — and a lease leaked on any one of them stops that job forever. `finally`
    is the only shape that cannot miss a path added later.
    """
    now = timezone.now()

    # Claim before the work, not after: the lease has to be visible to a second
    # replica for the entire duration of the run. Written with `update()` rather than
    # `save()` so a concurrent writer's other columns are not overwritten from a
    # stale in-memory copy.
    ScheduledJob.objects.filter(pk=job.pk).update(
        leased_until=now + timezone.timedelta(minutes=JOB_LEASE_MINUTES),
        leased_by=_lease_holder(),
    )

    try:
        if job.job_type in COLLECTION_JOBS and not collection_enabled():
            # Checked here, at the moment work is about to happen — not when the job was
            # scheduled. A kill switch has to work when someone is panicking.
            job.last_status = ScheduledJob.STATUS_SKIPPED
            job.last_detail = "Koleksi dihentikan (kill switch aktif)"
            job.last_run_at = now
            _reschedule(job, now, failed=False)
            job.save()
            return job

        handler = HANDLERS.get(job.job_type)
        try:
            if handler is None:
                raise RuntimeError(f"Jenis pekerjaan tidak dikenal: {job.job_type}")
            detail = handler(job.project)
        except Exception as exc:
            logger.exception("Pekerjaan terjadwal gagal: %s (%s)", job.job_type, job.project_id)
            job.consecutive_failures += 1
            job.last_status = ScheduledJob.STATUS_FAILED
            job.last_error = str(exc)[:500]
            job.last_detail = ""
            job.last_run_at = now
            _reschedule(job, now, failed=True)
            job.save()
            return job

        job.consecutive_failures = 0
        job.last_status = ScheduledJob.STATUS_OK
        job.last_error = ""
        job.last_detail = (detail or "")[:255]
        job.last_run_at = now
        _reschedule(job, now, failed=False)
        job.save()
        return job
    finally:
        # Unconditional release. `job.save()` above deliberately does not touch these
        # columns — the lease is scheduler state, not job outcome — so the clear has to
        # be its own write.
        ScheduledJob.objects.filter(pk=job.pk).update(leased_until=None, leased_by="")
        job.leased_until = None
        job.leased_by = ""


def run_due(now=None):
    """Run every job whose time has come. Returns the jobs that were run.

    The claim and the work are deliberately in separate transactions. Holding the
    row lock for the duration of the work — which it was, until F-06 — means a
    four-minute Apify collection pins a database connection for four minutes and, on
    Postgres, delays autovacuum. The lease takes over from there: it says who holds
    the job without holding anything.
    """
    now = now or timezone.now()
    ran = []

    for candidate in list(due_jobs(now).values_list("pk", flat=True)):
        with transaction.atomic():
            # SKIP LOCKED is what makes a second scheduler replica safe: it takes the
            # jobs this one has not claimed rather than blocking on them or, worse,
            # running the same collection twice and paying Apify twice for it.
            job = (
                ScheduledJob.objects.select_for_update(skip_locked=True)
                .filter(pk=candidate, enabled=True, next_run_at__lte=now)
                .filter(
                    models.Q(leased_until__isnull=True)
                    | models.Q(leased_until__lt=now)
                )
                .select_related("project")
                .first()
            )
            if job is None:
                continue
            # Claim inside the lock, run outside it. The lease is what carries the
            # claim past the end of this transaction.
            job.leased_until = now + timezone.timedelta(minutes=JOB_LEASE_MINUTES)
            job.leased_by = _lease_holder()
            job.save(update_fields=["leased_until", "leased_by"])

        ran.append(run_job(job))

    return ran
