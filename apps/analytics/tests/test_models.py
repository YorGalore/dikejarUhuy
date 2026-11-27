from django.test import TestCase
from django.utils import timezone

from apps.core.models import Platform, Project, Tenant
from apps.analytics.models import (
    Alert,
    AlertRule,
    AttributionTarget,
    Coalition,
    Mention,
    MentionAttribution,
    MentionDriver,
    NegativeDriver,
    PoliticalIssue,
)


class AnalyticsModelsTest(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Kemenko PMK")
        self.project = Project.objects.create(tenant=self.tenant, name="Program Pangan Rakyat")
        self.platform = Platform.objects.create(
            slug="x", display_name="X (Twitter)", method=Platform.METHOD_INTERNAL
        )

    def test_mention_str_and_defaults(self):
        mention = Mention.objects.create(
            project=self.project,
            platform=self.platform,
            author_handle="@warga_peduli21",
            content_snippet="Contoh sebutan",
            sentiment=Mention.SENTIMENT_NEGATIVE,
            emotion=Mention.EMOTION_ANGER,
            posted_at=timezone.now(),
        )
        self.assertIn("@warga_peduli21", str(mention))
        self.assertFalse(mention.is_political)

    def test_coalition_and_issue(self):
        coalition = Coalition.objects.create(
            name="Koalisi Nusantara Raya", slug="nusantara-raya",
            stance=Coalition.STANCE_PETAHANA, color="#4656C9",
        )
        issue = PoliticalIssue.objects.create(
            project=self.project,
            title="Distribusi Pangan Wilayah Timur", opened_at=timezone.now(),
            owner_label="Tim Respons Cepat",
        )
        mention = Mention.objects.create(
            project=self.project,
            platform=self.platform,
            author_handle="@gerakmaju_net",
            content_snippet="Isu politik",
            sentiment=Mention.SENTIMENT_NEUTRAL,
            emotion=Mention.EMOTION_TRUST,
            posted_at=timezone.now(),
            is_political=True,
            coalition=coalition,
            issue=issue,
        )
        self.assertEqual(mention.coalition, coalition)
        self.assertEqual(mention.issue, issue)

    def test_alert_ordering_is_most_recent_first(self):
        rule = AlertRule.objects.create(
            project=self.project,
            name="Rasio-Neg-3J", condition_summary="Negatif > 55% dalam 3 jam",
            channel=AlertRule.CHANNEL_WEBHOOK,
        )
        older = Alert.objects.create(
            project=self.project, rule=rule, severity=Alert.SEVERITY_WARNING, title="Lama", detail="...",
            triggered_at=timezone.now() - timezone.timedelta(hours=2),
        )
        newer = Alert.objects.create(
            project=self.project, rule=rule, severity=Alert.SEVERITY_CRITICAL, title="Baru", detail="...",
            triggered_at=timezone.now(),
        )
        self.assertEqual(list(Alert.objects.all()), [newer, older])


class MentionAnalysisModelsTest(TestCase):
    """A dashboard that prints a sentiment label without naming the model behind
    it asks the reader to trust a number with no attribution. F-04 fixes that by
    surfacing provenance on the mention itself, which only works if the row can
    report which stages actually ran. The bug these tests catch is a mention
    claiming an analysis stage that never produced it — either by inventing a
    model name, or by listing the same model twice when a stage wrote two rows."""

    def setUp(self):
        self.tenant = Tenant.objects.create(name="Kemenko PMK")
        self.project = Project.objects.create(tenant=self.tenant, name="Program Pangan Rakyat")
        self.platform = Platform.objects.create(
            slug="x", display_name="X (Twitter)", method=Platform.METHOD_INTERNAL
        )
        self.target = AttributionTarget.objects.create(
            project=self.project, name="Pemkab Kulon Progo"
        )
        self.driver = NegativeDriver.objects.create(
            project=self.project, name="Banjir", slug="banjir"
        )

    def _mention(self, **overrides):
        values = {
            "project": self.project,
            "platform": self.platform,
            "author_handle": "@warga_peduli21",
            "content_snippet": "Contoh sebutan",
            "sentiment": Mention.SENTIMENT_NEGATIVE,
            "emotion": Mention.EMOTION_ANGER,
            "posted_at": timezone.now(),
        }
        values.update(overrides)
        return Mention.objects.create(**values)

    def test_analysis_models_lists_each_stage_that_produced_the_row(self):
        mention = self._mention(
            sentiment_model="indobert-sentimen-v2",
            attribution_model="rule-based-v1",
            comment_intel_model="toxicity-id-v3",
        )
        MentionAttribution.objects.create(
            mention=mention, target=self.target,
            sentiment=Mention.SENTIMENT_NEGATIVE, model="llm-attribusi-v1",
        )
        MentionDriver.objects.create(
            mention=mention, driver=self.driver, model="llm-driver-v1",
        )

        stages = mention.analysis_models

        self.assertEqual(
            [entry["stage"] for entry in stages],
            ["Sentimen", "Sasaran kritik", "Alasan keluhan", "Analisis komentar"],
        )
        self.assertEqual(
            [entry["model"] for entry in stages],
            ["indobert-sentimen-v2", "llm-attribusi-v1", "llm-driver-v1", "toxicity-id-v3"],
        )

    def test_analysis_models_omits_stages_with_no_model(self):
        mention = self._mention(sentiment_model="indobert-sentimen-v2")

        stages = mention.analysis_models

        self.assertEqual(stages, [{"stage": "Sentimen", "model": "indobert-sentimen-v2"}])

    def test_analysis_models_deduplicates_repeated_models_within_a_stage(self):
        mention = self._mention()
        other_target = AttributionTarget.objects.create(
            project=self.project, name="Dinas PU"
        )
        for target in (self.target, other_target):
            MentionAttribution.objects.create(
                mention=mention, target=target,
                sentiment=Mention.SENTIMENT_NEGATIVE, model="llm-attribusi-v1",
            )

        stages = mention.analysis_models

        self.assertEqual(stages, [{"stage": "Sasaran kritik", "model": "llm-attribusi-v1"}])

    def test_analysis_models_returns_empty_list_when_no_model_is_recorded(self):
        mention = self._mention()

        self.assertEqual(mention.analysis_models, [])

    def test_analysis_models_issues_no_query_when_relations_are_prefetched(self):
        mention = self._mention(sentiment_model="indobert-sentimen-v2")
        MentionAttribution.objects.create(
            mention=mention, target=self.target,
            sentiment=Mention.SENTIMENT_NEGATIVE, model="llm-attribusi-v1",
        )
        MentionDriver.objects.create(
            mention=mention, driver=self.driver, model="llm-driver-v1",
        )
        loaded = (
            Mention.objects.select_related("platform")
            .prefetch_related("attributions", "drivers")
            .get(pk=mention.pk)
        )

        with self.assertNumQueries(0):
            stages = loaded.analysis_models

        self.assertEqual(len(stages), 3)
