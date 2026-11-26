"""F-06: work abandoned by a dead worker must become claimable again.

Why this is two problems, not one
---------------------------------
The proposal promises one thing — *"job gagal dapat diklaim ulang setelah masa sewa
berakhir"* — but there are two separate places a crashed worker leaves a corpse, and
they fail differently:

1. **`CollectionRun` left in `running`.** This is the permanent one. `_is_overlapping`
   reads that status, so a run that never finished silently disables *every future
   collection of that source*. No error is raised, the scheduler keeps ticking, the
   health panel keeps rendering — and no new data ever arrives for that source again.
   `test_integration_pipeline.test_data_survives_a_worker_that_dies_mid_run` documented
   this state and cleared it by hand, because there was no mechanism to clear it.

2. **`ScheduledJob` held by a transaction lock.** Less severe, but the lock is held for
   the whole job — four minutes for an Apify collection. A lock that long keeps a
   connection pinned and, on Postgres, delays autovacuum. It also cannot distinguish
   "worker died" from "worker is slow", because both look like a released lock.

So the tests below assert two things that sound similar and are not: that a *source*
unblocks after a crash, and that a *job* is leased rather than locked.

What must not break
-------------------
`select_for_update(skip_locked=True)` already works and stays. The lease and the lock
solve different problems: the lock stops two replicas claiming the same row *at the
same instant*, the lease stops a job being re-run *after the holder died*. Deleting
either one reopens the bug the other closes.
"""

import os
import socket
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from apps.core.models import Platform, Project, Tenant
from apps.governance import orchestrator, scheduling
from apps.governance.models import CollectionRun, ScheduledJob


def minutes_ago(n):
    return timezone.now() - timezone.timedelta(minutes=n)


class LeaseOnScheduledJobTest(TestCase):
    """The job row records who holds it and until when, so a crash is visible."""

    def setUp(self):
        self.tenant = Tenant.objects.create(name="Instansi A")
        self.project = Project.objects.create(tenant=self.tenant, name="Proyek A")
        self.job = ScheduledJob.objects.create(
            project=self.project,
            job_type=ScheduledJob.JOB_EVALUATE_ALERTS,
            cadence_minutes=15,
            next_run_at=minutes_ago(1),
        )

    def _run(self, handler):
        with mock.patch.dict(
            scheduling.HANDLERS, {ScheduledJob.JOB_EVALUATE_ALERTS: handler}
        ):
            return scheduling.run_due()

    def test_a_due_job_without_a_lease_is_still_claimable(self):
        """The pre-existing behaviour, which must survive this change untouched."""
        handler = mock.Mock(return_value="ok")
        self._run(handler)

        handler.assert_called_once_with(self.project)
        self.job.refresh_from_db()
        self.assertEqual(self.job.last_status, ScheduledJob.STATUS_OK)

    def test_a_job_with_a_live_lease_is_not_due(self):
        """A second worker must not pick up a job someone else is already running."""
        ScheduledJob.objects.filter(pk=self.job.pk).update(
            leased_until=timezone.now() + timezone.timedelta(minutes=10),
            leased_by="mesin-lain:4242",
        )

        self.assertEqual(list(scheduling.due_jobs()), [])

        handler = mock.Mock(return_value="ok")
        self._run(handler)
        handler.assert_not_called()

    def test_an_expired_lease_makes_the_job_due_again(self):
        """The whole point of F-06: the worker that held this is gone.

        An expired lease is the only evidence a crashed worker leaves behind, so the
        job has to come back on its own — nobody is going to clear it by hand at 3am.
        """
        ScheduledJob.objects.filter(pk=self.job.pk).update(
            leased_until=minutes_ago(1),
            leased_by="mesin-mati:99",
        )

        self.assertIn(self.job.pk, [j.pk for j in scheduling.due_jobs()])

        handler = mock.Mock(return_value="ok")
        self._run(handler)
        handler.assert_called_once_with(self.project)

    def test_claiming_a_job_records_the_holder_and_the_expiry(self):
        """Who holds it has to be readable while the job runs, not only after.

        The handler is where the lease is observed: it is the only moment the job is
        genuinely in flight. A lease written after the work finishes would record
        nothing useful and expire before it ever mattered.
        """
        observed = {}

        def handler(project):
            row = ScheduledJob.objects.get(pk=self.job.pk)
            observed["leased_by"] = row.leased_by
            observed["leased_until"] = row.leased_until
            return "ok"

        self._run(handler)

        self.assertEqual(
            observed["leased_by"], f"{socket.gethostname()}:{os.getpid()}"
        )
        self.assertIsNotNone(observed["leased_until"])
        self.assertGreater(observed["leased_until"], timezone.now())

    def test_finishing_a_job_releases_its_lease(self):
        """A lease left behind after success is a job that never runs again."""
        self._run(mock.Mock(return_value="ok"))

        self.job.refresh_from_db()
        self.assertIsNone(self.job.leased_until)
        self.assertEqual(self.job.leased_by, "")

    def test_a_failing_job_releases_its_lease_too(self):
        """The failure path is where a forgotten release would be permanent.

        `run_job` swallows handler exceptions by design, so a `finally` is the only
        shape that covers every exit — including the kill-switch early return, which
        never reaches the handler at all.
        """
        self._run(mock.Mock(side_effect=RuntimeError("apify ditolak")))

        self.job.refresh_from_db()
        self.assertEqual(self.job.last_status, ScheduledJob.STATUS_FAILED)
        self.assertIsNone(self.job.leased_until)
        self.assertEqual(self.job.leased_by, "")

    def test_a_kill_switch_skip_releases_its_lease(self):
        """The third exit path. A halt that leaks a lease stops collection for good."""
        collect_job = ScheduledJob.objects.create(
            project=self.project,
            job_type=ScheduledJob.JOB_COLLECT,
            cadence_minutes=30,
            next_run_at=minutes_ago(1),
        )
        scheduling.set_collection_enabled(False, actor="Super Admin")

        with mock.patch.dict(scheduling.HANDLERS, {ScheduledJob.JOB_COLLECT: mock.Mock()}):
            scheduling.run_due()

        collect_job.refresh_from_db()
        self.assertEqual(collect_job.last_status, ScheduledJob.STATUS_SKIPPED)
        self.assertIsNone(collect_job.leased_until)

    def test_each_due_job_runs_once_per_pass(self):
        """`select_for_update(skip_locked=True)` must still be doing its job.

        Two due jobs, one pass: the guard against double-claiming is not replaced by
        the lease, it sits underneath it.
        """
        other = ScheduledJob.objects.create(
            project=self.project,
            job_type=ScheduledJob.JOB_DETECT_COORDINATION,
            cadence_minutes=30,
            next_run_at=minutes_ago(1),
        )
        alerts = mock.Mock(return_value="ok")
        coordination = mock.Mock(return_value="ok")
        with mock.patch.dict(
            scheduling.HANDLERS,
            {
                ScheduledJob.JOB_EVALUATE_ALERTS: alerts,
                ScheduledJob.JOB_DETECT_COORDINATION: coordination,
            },
        ):
            scheduling.run_due()

        alerts.assert_called_once()
        coordination.assert_called_once()
        other.refresh_from_db()
        self.assertEqual(other.last_status, ScheduledJob.STATUS_OK)


class AbandonedRunReclaimTest(TestCase):
    """The permanent stall: a `running` row that no process will ever finish."""

    def setUp(self):
        self.tenant = Tenant.objects.create(name="Instansi A")
        self.project = Project.objects.create(tenant=self.tenant, name="Proyek A")
        self.platform = Platform.objects.create(
            slug="x", display_name="X", method=Platform.METHOD_APIFY
        )
        from apps.governance.models import PlatformIntegration

        PlatformIntegration.objects.create(
            project=self.project,
            platform=self.platform,
            method=PlatformIntegration.METHOD_APIFY,
            is_active=True,
        )
        from apps.governance.models import MonitoringKeyword

        self.keyword = MonitoringKeyword.objects.create(
            project=self.project, keyword="pangan", is_active=True
        )

    def _abandon_run(self, minutes):
        """Reproduce a worker that died: the row says `running`, the worker does not."""
        run = CollectionRun.objects.create(
            project=self.project,
            source="x",
            status=CollectionRun.STATUS_RUNNING,
            keywords_count=1,
        )
        CollectionRun.objects.filter(pk=run.pk).update(started_at=minutes_ago(minutes))
        return run

    def _collect(self):
        with mock.patch.object(
            orchestrator.apify_crawler, "collect", return_value=[]
        ) as collect:
            runs = orchestrator.collect_platform(
                self.project, self.platform, [self.keyword], "token-uji"
            )
        return runs, collect

    def test_a_run_still_in_flight_still_blocks_a_second_collection(self):
        """The guard must keep working — this is what stops Apify being paid twice."""
        self._abandon_run(minutes=2)

        runs, collect = self._collect()

        collect.assert_not_called()
        self.assertEqual(runs.status, CollectionRun.STATUS_SKIPPED)

    def test_a_run_abandoned_by_a_dead_worker_stops_blocking_the_source(self):
        """F-06, stated as the bug it actually is.

        Without this, one killed process disables that source permanently: every
        later cycle reads `running`, skips, and reports a skip that looks like
        ordinary backpressure.
        """
        self._abandon_run(minutes=orchestrator.COLLECTION_LEASE_MINUTES + 1)

        runs, collect = self._collect()

        collect.assert_called_once()
        self.assertEqual(runs.status, CollectionRun.STATUS_COMPLETED)

    def test_an_abandoned_run_is_closed_as_failed_rather_than_left_running(self):
        """Recovery has to be recorded, not silently forgotten.

        If the stale row stayed `running` after the reclaim, the ledger would claim
        two simultaneous collections of one source — the exact thing the guard exists
        to prevent — and `collection_health` would keep counting it as in flight.
        """
        stuck = self._abandon_run(minutes=orchestrator.COLLECTION_LEASE_MINUTES + 1)

        self._collect()

        stuck.refresh_from_db()
        self.assertEqual(stuck.status, CollectionRun.STATUS_FAILED)
        self.assertIsNotNone(stuck.finished_at)
        self.assertIn("Ditinggalkan", stuck.error)
        self.assertEqual(
            CollectionRun.objects.filter(
                project=self.project,
                source="x",
                status=CollectionRun.STATUS_RUNNING,
            ).count(),
            0,
        )

    def test_the_news_path_recovers_abandoned_runs_the_same_way(self):
        """Two collection paths, one guard. A fix on only the Apify path is half a fix.

        This is the same shape of miss Gelombang 6 found in the dedup work: the
        Apify path was tested, the RSS path was assumed.
        """
        from apps.governance.models import MonitoredDomain

        domain = MonitoredDomain.objects.create(
            project=self.project,
            domain="rri.co.id",
            adapter="portal-rss",
            feed_url="https://rri.co.id/rss",
        )
        run = CollectionRun.objects.create(
            project=self.project,
            source="news:rri.co.id",
            status=CollectionRun.STATUS_RUNNING,
            keywords_count=1,
        )
        CollectionRun.objects.filter(pk=run.pk).update(
            started_at=minutes_ago(orchestrator.COLLECTION_LEASE_MINUTES + 1)
        )

        fake_result = {"new_mentions": 0, "sources_scanned": 1, "errors": []}
        with mock.patch(
            "apps.governance.scraping.run_scan", return_value=fake_result
        ) as scan:
            collected = orchestrator.collect_news_source(
                self.project, self.platform, domain, [self.keyword]
            )

        scan.assert_called_once()
        self.assertEqual(collected.status, CollectionRun.STATUS_COMPLETED)
        run.refresh_from_db()
        self.assertEqual(run.status, CollectionRun.STATUS_FAILED)

    def test_a_reclaimed_run_is_not_rescanned_into_duplicates(self):
        """Recovery must not turn into duplication.

        The killed worker may have stored mentions before it died. Reclaiming the run
        and collecting again is only safe because deduplication does not depend on the
        ledger — this asserts that, at the layer where the reclaim happens.
        """
        from apps.analytics.models import Mention

        self._abandon_run(minutes=orchestrator.COLLECTION_LEASE_MINUTES + 1)
        # Written as the killed worker would have written it: the row landed, the
        # ledger did not. This is the exact state `ingest_items` leaves behind,
        # because it commits before the run status is written.
        Mention.objects.create(
            project=self.project,
            platform=self.platform,
            content_snippet="Distribusi pangan berjalan baik di Kulon Progo",
            source_identity="ext:tw-1001",
            posted_at=timezone.now(),
            collected_at=timezone.now(),
            collector="apify",
        )
        items = [
            {
                "external_id": "tw-1001",
                "url": "https://x.com/warga_a/status/1001",
                "content": "Distribusi pangan berjalan baik di Kulon Progo",
                "author": "warga_a",
                "engagement_count": 3,
                "reach": 100,
                "platform": "x",
                "matched_keyword": "pangan",
            }
        ]
        with mock.patch.object(orchestrator.apify_crawler, "collect", return_value=items):
            orchestrator.collect_platform(
                self.project, self.platform, [self.keyword], "token-uji"
            )

        self.assertEqual(Mention.objects.filter(project=self.project).count(), 1)
