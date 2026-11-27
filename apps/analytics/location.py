"""Location derivation (F-07): where a mention is about, and how sure we are.

Why a module and not a few lines in ingestion
---------------------------------------------
Deriving a location is the one enrichment step whose output *looks* like a fact. A
sentiment score is obviously a judgement; "Kulon Progo" in a column reads as something
the platform knows. If a guess and a quote render identically, the evidence panel stops
being evidence — which is the whole product argument.

So the derivation and its provenance are written together, by one function, and nothing
else writes those five columns — province, regency, confidence, source, note.

Why the answer is "the place the text keeps returning to"
---------------------------------------------------------
The first version of this module took the *longest* matching name. That is wrong on real
news copy. Two rows in the corpus proved it: an article titled "Bupati Kulon Progo" that
names Kulon Progo nine times and mentions "Kota Yogyakarta" once, at the end, in a list
of five regencies, was filed under Kota Yogyakarta — because that string is longer.

A list is not a subject. So the matcher counts how often each place is named and takes
the one the text keeps returning to; length only breaks ties. Overlapping names are
resolved by consuming the span, so `Kota Yogyakarta` does not also count as `Yogyakarta`.

And because a text that names five regencies genuinely does not have one location, the
score falls as the winner's share of the mentions falls. A winner with nine of eleven
mentions is nearly certain; one with two of eleven is a guess, and the number says so.

No fuzzy tier
-------------
Indonesian place names collide with ordinary word stems (`Sleman`/`Slemanan`,
`Bantul`/`Bantulan`), and a fuzzy matcher over 5.785 short social posts would produce
confident nonsense at a rate no analyst could audit. A missed location is a gap; a wrong
location is a false statement in a provenance panel. Match exactly or say nothing.

Why aliases live in the database
--------------------------------
"DIY" is not derivable from "DI Yogyakarta" by any rule worth writing. Neither is
"Jogja", "Jateng", or "KP". Every one of them is a convention the tenant knows and the
code does not, so they belong on the `Province`/`Regency` rows as data — editable
without a deploy, and visible to whoever audits why a post was placed where it was.
"""
import re
from dataclasses import dataclass
from functools import lru_cache

from apps.core.models import Province, Regency

from .models import Mention

# A regency named in the text is a statement; a province named in the text pins a wider
# area and is a weaker claim about where the post is actually from. The score is not
# decoration — it is what stops "warga DIY" from being filed with the same certainty as
# "warga Kulon Progo".
CONFIDENCE_REGENCY = 1.0
CONFIDENCE_PROVINCE = 0.6

# A winner among several named regencies keeps this much of the gap between the
# province-level score and certainty, scaled by its share of the mentions. A regency
# with every mention lands at 1.0; one with half of them lands near 0.8.
AMBIGUITY_FLOOR = CONFIDENCE_PROVINCE

# An alias is weaker evidence than the canonical name: "Jogja" is what people write,
# but it is also looser than "DI Yogyakarta".
ALIAS_PENALTY = 0.9

_WORD_START = r"(?<![A-Za-z])"
_WORD_END = r"(?![A-Za-z])"

KIND_REGENCY = "regency"
KIND_PROVINCE = "province"


@dataclass(frozen=True)
class DerivedLocation:
    """What was found, the strength of the evidence, and why in plain language."""

    province: object
    regency: object
    confidence: float
    source: str
    evidence: str
    note: str


@dataclass(frozen=True)
class _Candidate:
    term: str
    target: object
    kind: str
    is_alias: bool


@lru_cache(maxsize=4096)
def _pattern(term):
    """A whole-word pattern for one place name or alias.

    `\\b` is not enough: Python treats `_` and digits as word characters, and these
    names sit in Indonesian text where the next character is often a suffix. Explicit
    letter lookarounds are what reject `Slemanan` while still accepting `Sleman`.
    """
    return re.compile(rf"{_WORD_START}{re.escape(term)}{_WORD_END}", re.IGNORECASE)


def _candidates():
    """Every name and alias the tenant has, tagged with what it points at."""
    candidates = []
    for regency in Regency.objects.select_related("province"):
        candidates.append(_Candidate(regency.name, regency, KIND_REGENCY, False))
        for alias in regency.aliases or []:
            candidates.append(_Candidate(alias, regency, KIND_REGENCY, True))
    for province in Province.objects.all():
        candidates.append(_Candidate(province.name, province, KIND_PROVINCE, False))
        for alias in province.aliases or []:
            candidates.append(_Candidate(alias, province, KIND_PROVINCE, True))
    return candidates


class Matcher:
    """The candidate set, loaded once.

    `derive()` re-reading every province and regency per mention would turn a batch of
    5.785 rows into 5.785 table scans. The rest of ingestion already builds its
    pipelines once per batch for the same reason, so this follows that shape.

    Hold one of these for the life of a batch, not for the life of a process: a tenant
    editing an alias expects the next batch to see it.
    """

    def __init__(self):
        self.candidates = _candidates()

    def derive(self, text):
        return _derive(text, self.candidates)


def derive(text):
    """Find the location the text is actually about, or return None.

    Convenience wrapper for one-off calls. Batch callers should hold a `Matcher`.
    """
    return _derive(text, _candidates())


def _spans(text, candidates):
    """Non-overlapping match spans, longest term first at each position.

    Without span consumption `Kota Yogyakarta` would also register as a mention of
    `Yogyakarta`, and a list of regencies would look like repeated mentions of each.
    """
    found = []
    for candidate in candidates:
        if not candidate.term:
            continue
        for match in _pattern(candidate.term).finditer(text):
            found.append(
                (match.start(), match.end(), candidate)
            )
    # Earliest first; at the same start, the longest term wins, so a full name is
    # never shadowed by a prefix of itself.
    found.sort(key=lambda item: (item[0], -(item[1] - item[0])))

    accepted = []
    last_end = -1
    for start, end, candidate in found:
        if start < last_end:
            continue
        accepted.append((start, end, candidate))
        last_end = end
    return accepted


def _tally(spans):
    """Group accepted spans by target: count, first position, longest term used."""
    tally = {}
    for start, _end, candidate in spans:
        key = (candidate.kind, candidate.target.pk)
        entry = tally.setdefault(
            key,
            {
                "target": candidate.target,
                "kind": candidate.kind,
                "count": 0,
                "first": start,
                "longest": 0,
                "terms": set(),
                "aliases_only": True,
            },
        )
        entry["count"] += 1
        entry["first"] = min(entry["first"], start)
        entry["longest"] = max(entry["longest"], len(candidate.term))
        entry["terms"].add(candidate.term)
        if not candidate.is_alias:
            entry["aliases_only"] = False
    return list(tally.values())


def _rank(entries):
    """Most-mentioned first, then earliest, then longest term.

    Count before position because a subject is repeated and a list is not; position
    before length so two single mentions resolve to the one the author led with.
    """
    return sorted(
        entries,
        key=lambda entry: (-entry["count"], entry["first"], -entry["longest"]),
    )


def _note_for(entry, total_regency_mentions, regencies_named):
    """A sentence a reader can check against the post itself."""
    if entry["kind"] == KIND_PROVINCE:
        if entry["aliases_only"]:
            term = sorted(entry["terms"])[0]
            return (
                f"Teks hanya menyebut provinsi, lewat singkatan \u201c{term}\u201d, "
                "bukan kabupaten/kotanya."
            )
        return "Teks hanya menyebut provinsi, bukan kabupaten/kotanya."

    if regencies_named <= 1:
        if entry["aliases_only"]:
            term = sorted(entry["terms"])[0]
            return f"Nama wilayah disebut lewat alias \u201c{term}\u201d."
        return "Nama kabupaten/kota disebut langsung di teks."

    share = entry["count"] / max(total_regency_mentions, 1)
    return (
        f"Teks menyebut {regencies_named} kabupaten/kota; ini yang paling sering "
        f"muncul ({entry['count']} dari {total_regency_mentions} sebutan, "
        f"{share:.0%})."
    )


def _derive(text, candidates):
    text = text or ""
    if not text.strip():
        return None

    tally = _tally(_spans(text, candidates))
    if not tally:
        return None

    regencies = [entry for entry in tally if entry["kind"] == KIND_REGENCY]
    if regencies:
        ranked = _rank(regencies)
        winner = ranked[0]

        # Same name in two provinces: the text does not say which one. Picking either
        # would be inventing an answer, so the mention stays unlocated and a later
        # pass — or an analyst — can resolve it.
        tied = [
            entry
            for entry in ranked
            if entry["count"] == winner["count"]
            and entry["first"] == winner["first"]
            and entry["longest"] == winner["longest"]
        ]
        if len({entry["target"].pk for entry in tied}) > 1:
            return None

        total = sum(entry["count"] for entry in regencies)
        share = winner["count"] / total
        base = AMBIGUITY_FLOOR + (1.0 - AMBIGUITY_FLOOR) * share
        confidence = base * (ALIAS_PENALTY if winner["aliases_only"] else 1.0)
        regency = winner["target"]
        return DerivedLocation(
            province=regency.province,
            regency=regency,
            confidence=round(confidence, 2),
            source=Mention.LOCATION_EXPLICIT,
            evidence=sorted(winner["terms"], key=len, reverse=True)[0],
            note=_note_for(winner, total, len(regencies)),
        )

    ranked = _rank(tally)
    winner = ranked[0]
    province = winner["target"]
    confidence = CONFIDENCE_PROVINCE * (
        ALIAS_PENALTY if winner["aliases_only"] else 1.0
    )
    return DerivedLocation(
        province=province,
        regency=None,
        confidence=round(confidence, 2),
        source=Mention.LOCATION_EXPLICIT,
        evidence=sorted(winner["terms"], key=len, reverse=True)[0],
        note=_note_for(winner, winner["count"], 0),
    )


def apply(mention, *, province, regency, source, confidence=None, note=""):
    """Write a location decision onto a mention, with its provenance.

    The single writer for all five columns. `confidence` defaults to the ceiling for
    the given source so a caller stating a location does not also have to invent a
    number, while an inferred one has to pass its own.
    """
    if source not in dict(Mention.LOCATION_SOURCE_CHOICES):
        raise ValueError(f"Sumber lokasi tidak dikenal: {source!r}")

    if confidence is None:
        confidence = 1.0 if source != Mention.LOCATION_INFERRED else CONFIDENCE_PROVINCE

    mention.province = province
    mention.regency = regency
    mention.location_source = source
    mention.location_confidence = confidence
    mention.location_note = note
    mention.save(
        update_fields=[
            "province",
            "regency",
            "location_source",
            "location_confidence",
            "location_note",
        ]
    )
    return mention


def enrich(mention, text=None, matcher=None):
    """Derive and apply, unless a human already decided.

    Returns the `DerivedLocation` or None. Derivation failure is the caller's to
    contain: a mention that lands without a location is recoverable by a later pass,
    while one lost to a matcher bug is not.

    Pass a `Matcher` when enriching a batch; one-off callers can leave it out.
    """
    # An analyst's decision is final. Same rule the taxonomy already follows: an
    # automatic pass that overwrites a manual correction silently destroys the only
    # labels in the corpus that can be trusted.
    if mention.location_source == Mention.LOCATION_MANUAL:
        return None

    source_text = text if text is not None else mention.content_snippet
    derived = matcher.derive(source_text) if matcher else derive(source_text)
    if derived is None:
        return None

    apply(
        mention,
        province=derived.province,
        regency=derived.regency,
        source=derived.source,
        confidence=derived.confidence,
        note=derived.note,
    )
    return derived
