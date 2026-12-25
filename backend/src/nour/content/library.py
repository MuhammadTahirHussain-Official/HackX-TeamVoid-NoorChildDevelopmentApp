"""Content as code (D-36): loads and validates everything under `content/`. Bad content stops the app at start."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from nour.rules_engine.json_logic import evaluate
from nour.rules_engine.text_safety import TextSafety

LOCALES = ("en", "ur", "ur-Latn")
AI_LICENCES = frozenset({"OWN", "WHO_CC_BY_NC_SA_3_IGO", "CDC_LTSAE"})
LICENCES = AI_LICENCES | {"RESEARCH_CITATION", "PRINCIPLES_ONLY", "LINK_ONLY", "YOUTUBE_EMBED", "OFL_FONT"}
BIDI = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
Domain = Literal["ENG", "COM", "PLY", "DLS", "REG", "RDG", "OUT"]


class ContentError(ValueError):
    pass


class _C(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Texts(_C):
    en: list[str]
    ur: list[str]
    ur_latn: list[str] = Field(alias="ur-Latn")

    def get(self, locale: str) -> list[str]:
        return self.ur_latn if locale == "ur-Latn" else self.ur if locale == "ur" else self.en

    @model_validator(mode="after")
    def same_shape(self) -> Texts:
        if not len(self.en) == len(self.ur) == len(self.ur_latn) or not all(
            t.strip() for x in LOCALES for t in self.get(x)
        ):
            raise ValueError("every language needs the same texts")
        return self


class Activity(Texts):
    slug: str = Field(pattern=r"^[a-z0-9-]+$")
    ladder: str | None
    domain: Domain
    also: list[Domain] = []
    level: int = Field(ge=1, le=3)
    age: tuple[int, int]
    min: tuple[int, int]
    setting: list[Literal["indoor", "outdoor", "bath", "meal", "travel"]] = Field(min_length=1)
    materials: list[str]
    no_materials: bool = False
    interests: list[str]
    sensory: list[str]
    calm: int = Field(ge=1, le=3)
    lead: list[Literal["parent_ok", "caregiver_ok"]] = Field(min_length=1)
    screen_swap: bool
    participants: Literal[1, 2] = 1
    youtube: str | None = None


class Strategy(Texts):
    slug: str
    anchor: str
    domain: Domain


class TreeBranch(Texts):
    code: str


class Document(BaseModel):
    slug: str
    domain: Domain
    title: dict[str, str]
    body: dict[str, str]
    q: dict[str, list[str]]
    needs: dict[str, str] = {}


class Referral(_C):
    code: str
    tier: Literal["URGENT", "PROMPT", "ROUTINE"]
    card: str
    always_full: bool = False
    when: dict[str, Any]
    tests: list[dict[str, Any]] = Field(min_length=1)


class Library(BaseModel):
    version: str
    review_status: str
    activities: dict[str, Activity]
    strategies: dict[str, Strategy]
    tree: list[TreeBranch]
    assistant: dict[str, dict[str, str]]
    documents: dict[str, Document]
    refusals: dict[str, dict[str, str]]
    ruleset: dict[str, Any]
    cards: dict[str, dict[str, list[str]]]
    checkins: dict[str, Any]
    referral_version: str
    referral_rules: list[Referral]
    directory: dict[str, Any]

    def catalogue(self, disabled: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
        """Activities in the planner's format (§10.4); switched-off items are left out (kill switch)."""
        return [
            {
                "activity_id": a.slug,
                "domains": [a.domain, *a.also],
                "ladder_code": a.ladder,
                "level": a.level,
                "age_min": a.age[0],
                "age_max": a.age[1],
                "setting": list(a.setting),
                "who_can_run": list(a.lead),
                "participants": a.participants,
                "calm_level": a.calm,
                "sensory_tags": a.sensory,
                "interest_tags": a.interests,
                "materials": a.materials,
                "no_materials_variant": a.no_materials,
                "screen_replacement_fit": a.screen_swap,
            }
            for a in self.activities.values()
            if a.slug not in disabled
        ]

    def step(self, slug: str, delta: int) -> str | None:
        """The easier (-1) or harder (+1) activity on the same ladder."""
        a = self.activities[slug]
        return next(
            (
                b.slug
                for b in self.activities.values()
                if a.ladder and b.ladder == a.ladder and b.level == a.level + delta
            ),
            None,
        )


def read_yaml(path: Path) -> dict[str, Any]:
    text = unicodedata.normalize("NFC", BIDI.sub("", path.read_text(encoding="utf-8-sig")))
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ContentError(f"{path.name}: not valid YAML") from e
    if not isinstance(data, dict):
        raise ContentError(f"{path.name}: must be a mapping")
    return data


def check_header(name: str, data: dict[str, Any], *, allow_sample: bool, ai: bool = False) -> None:
    licence, status = data.get("licence", "OWN"), data.get("review_status")
    if licence not in LICENCES:
        raise ContentError(f"{name}: unknown licence {licence}")
    if (ai or data.get("ai_ingestible")) and licence not in AI_LICENCES:
        raise ContentError(f"{name}: {licence} must never be used for AI")
    if status == "approved" and not data.get("approved_by"):
        raise ContentError(f"{name}: approved content needs an approver")
    if status not in ("approved", "sample_unapproved"):
        raise ContentError(f"{name}: review_status is missing")
    if status == "sample_unapproved" and not allow_sample:
        raise ContentError(f"{name}: sample content is not allowed here")


class ClaimScanner:
    """Banned-claim lexicon (SAF-20) for content, templates and generated text."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.patterns = [(p["code"], re.compile(p["re"], re.I)) for p in data["patterns"]]
        self.allowed: list[str] = data.get("allow_exact", [])

    def scan(self, text: str) -> list[str]:
        for sentence in self.allowed:
            text = text.replace(sentence, "")
        return sorted({code for code, rx in self.patterns if rx.search(text)})


def _unique(items: list[Any], name: str) -> dict[str, Any]:
    out = {i.slug: i for i in items}
    if len(out) != len(items):
        raise ContentError(f"{name}: duplicate slug")
    return out


def load_library(root: Path, *, allow_sample: bool = True) -> Library:
    act = read_yaml(root / "activities" / "library.yaml")
    kb = read_yaml(root / "knowledge" / "kb.yaml")
    ref = read_yaml(root / "templates" / "refusals.yaml")
    rules = read_yaml(max((root / "planner_rulesets").glob("*.yaml")))
    check_header("activities", act, allow_sample=allow_sample)
    check_header("knowledge", kb, allow_sample=allow_sample, ai=True)
    check_header("refusals", ref, allow_sample=allow_sample)
    check_header("ruleset", rules, allow_sample=allow_sample)
    cards = read_yaml(root / "templates" / "cards.yaml")
    checkins = read_yaml(root / "questionnaires" / "checkins.yaml")
    helper = read_yaml(root / "templates" / "assistant.yaml")
    referral = read_yaml(root / "rules" / "referral.yaml")
    for name, data in (
        ("cards", cards),
        ("checkins", checkins),
        ("referral", referral),
        ("assistant", helper),
    ):
        check_header(name, data, allow_sample=allow_sample)
    ladders = act["ladders"]
    try:
        items = [Activity(**{"domain": ladders.get(a.get("ladder")), **a}) for a in act["activities"]]
        lib = Library(
            version="",
            review_status=act["review_status"],
            activities=_unique(items, "activities"),
            strategies=_unique([Strategy(**s) for s in act["strategies"]], "strategies"),
            tree=[TreeBranch(**b) for b in act["not_responding"]],
            assistant=helper["texts"],
            documents=_unique([Document(**d) for d in kb["documents"]], "knowledge"),
            refusals={t["code"]: t["text"] for t in ref["templates"]},
            ruleset=rules,
            cards=cards["cards"],
            checkins=checkins,
            referral_version=f"{referral['version']}-{referral['review_status'][:6]}",
            referral_rules=[Referral(**r) for r in referral["rules"]],
            directory=read_yaml(root / "directory.yaml"),
        )
    except ValidationError as e:
        raise ContentError(str(e)) from e
    lib.version = hashlib.sha256(lib.model_dump_json().encode()).hexdigest()[:12]
    scanner = ClaimScanner(read_yaml(root / "rules" / "banned_claims.yaml"))
    items_: list[Activity | Strategy] = [*lib.activities.values(), *lib.strategies.values()]
    texts = [(a.slug, " ".join(a.get(x))) for a in items_ for x in LOCALES]
    for d in lib.documents.values():
        if any(not d.title.get(x) or not d.body.get(x) or not d.q.get(x) for x in LOCALES):
            raise ContentError(f"{d.slug}: a language is missing")
        texts += [(d.slug, d.body[x]) for x in LOCALES]
    texts += [(code, t[x]) for code, t in {**lib.refusals, **lib.assistant}.items() for x in LOCALES]
    for key, card in lib.cards.items():
        if len({len(card[x]) for x in LOCALES}) != 1:
            raise ContentError(f"card {key}: the languages differ")
        texts += [(key, " ".join(card[x])) for x in LOCALES]
    for rule in lib.referral_rules:  # a rule whose own cases fail is never loaded (FR-REF-01)
        if rule.card not in lib.cards or any(
            evaluate(rule.when, t["facts"]) is not t["fires"] for t in rule.tests
        ):
            raise ContentError(f"{rule.code}: card or test cases are wrong")
    for name, text in texts:
        if found := scanner.scan(text):
            raise ContentError(f"{name}: banned claim {found}")
    return lib


@lru_cache(maxsize=4)
def library(root: Path, allow_sample: bool = True) -> Library:
    return load_library(root, allow_sample=allow_sample)


@lru_cache(maxsize=4)
def claim_scanner(root: Path) -> ClaimScanner:
    return ClaimScanner(read_yaml(root / "rules" / "banned_claims.yaml"))


@lru_cache(maxsize=4)
def text_safety(root: Path) -> TextSafety:
    return TextSafety(read_yaml(root / "rules" / "text_safety.yaml"))


@lru_cache(maxsize=4)
def intent_router(root: Path) -> TextSafety:
    """Lexicon router (§12.2 step 3); the same matcher as the safety rules, with intents as keys."""
    return TextSafety(read_yaml(root / "templates" / "assistant.yaml")["router"])
