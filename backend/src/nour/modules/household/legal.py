"""Versioned legal notices, content as code (`content/legal/<doc_type>.<locale>.md`, ADR-16).

Changing a notice's text requires bumping `version` in its front matter; consents recorded against an older version
are re-prompted (FR-HH-04).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nour.modules.household.models import CONSENT_DOC, DOC_TYPES, LegalDocument

LOCALES = ("ur", "ur-Latn", "en")


class NoticeError(ValueError):
    pass


@dataclass(frozen=True)
class Notice:
    doc_type: str
    locale: str
    version: int
    title: str
    body_md: str
    review_status: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(f"{self.title}\n{self.body_md}".encode()).hexdigest()


def parse_notice(doc_type: str, locale: str, text: str) -> Notice:
    if not text.startswith("---\n"):
        raise NoticeError(f"{doc_type}.{locale}: missing front matter")
    head, sep, body = text[4:].partition("\n---\n")
    if not sep:
        raise NoticeError(f"{doc_type}.{locale}: unterminated front matter")
    meta: dict[str, str] = {}
    for line in head.splitlines():
        key, colon, value = line.partition(":")
        if colon:
            meta[key.strip()] = value.strip()
    try:
        version = int(meta["version"])
        title = meta["title"]
    except (KeyError, ValueError) as exc:
        raise NoticeError(f"{doc_type}.{locale}: version and title are required") from exc
    if version < 1 or not title or not body.strip():
        raise NoticeError(f"{doc_type}.{locale}: empty notice")
    return Notice(
        doc_type, locale, version, title, body.strip(), meta.get("review_status", "sample_unapproved")
    )


@lru_cache(maxsize=4)
def load_notices(root: Path) -> dict[tuple[str, str], Notice]:
    notices: dict[tuple[str, str], Notice] = {}
    for doc_type in DOC_TYPES:
        for locale in LOCALES:
            path = root / "legal" / f"{doc_type}.{locale}.md"
            if not path.is_file():
                raise NoticeError(f"missing notice {path.name}")
            notices[(doc_type, locale)] = parse_notice(doc_type, locale, path.read_text(encoding="utf-8"))
        versions = {notices[(doc_type, loc)].version for loc in LOCALES}
        if len(versions) != 1:
            raise NoticeError(f"{doc_type}: all locales must share one version")
    return notices


def current_version(root: Path, doc_type: str) -> int:
    return load_notices(root)[(doc_type, "en")].version


def consent_version(root: Path, consent_type: str) -> int:
    """The notice version an adult sees today for this consent."""
    return current_version(root, CONSENT_DOC[consent_type])


async def ensure_document(session: AsyncSession, notice: Notice) -> LegalDocument:
    row = await session.scalar(
        select(LegalDocument).where(
            LegalDocument.doc_type == notice.doc_type,
            LegalDocument.version == notice.version,
            LegalDocument.locale == notice.locale,
        )
    )
    if row is None:
        row = LegalDocument(
            doc_type=notice.doc_type,
            version=notice.version,
            locale=notice.locale,
            title=notice.title,
            body_md=notice.body_md,
            sha256=notice.sha256,
            review_status=notice.review_status,
        )
        session.add(row)
        await session.flush()
    elif row.sha256 != notice.sha256:
        raise NoticeError(
            f"{notice.doc_type}.{notice.locale} v{notice.version} changed without a version bump"
        )
    return row
