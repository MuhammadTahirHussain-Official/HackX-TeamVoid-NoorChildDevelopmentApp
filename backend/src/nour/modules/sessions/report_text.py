"""Fixed texts and layout for printable pages. Fonts come from the app; nothing is loaded from elsewhere."""

from __future__ import annotations

from html import escape
from typing import Any

TEXT: dict[str, dict[str, Any]] = {
    "en": {
        "title": "Information for your doctor or therapist", "sheet": "This week", "child": "Child", "age": "Age (years:months)",
        "raised": "Points to discuss", "now": "Skills parents see now", "next": "Not seen yet", "none": "Nothing noted.",
        "practice": "Practice at home, last 8 weeks", "times": "Play moments", "days": "Days", "screen": "Screen minutes on a weekday (parent estimate)",
        "questions": "Our questions", "note": "Parent-reported information collected with the Noor app. Not a clinical assessment.",
        "domain": {"ENG": "Connecting", "COM": "Talking", "PLY": "Playing", "DLS": "Daily skills", "REG": "Calm body", "RDG": "Books and songs", "OUT": "Moving"},
        "week": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    },
    "ur": {
        "title": "ڈاکٹر یا تھراپسٹ کے لیے معلومات", "sheet": "یہ ہفتہ", "child": "بچہ", "age": "عمر (سال:ماہ)",
        "raised": "بات کرنے کے نکات", "now": "جو مہارتیں والدین دیکھتے ہیں", "next": "جو ابھی نظر نہیں آئیں", "none": "کچھ درج نہیں۔",
        "practice": "گھر میں مشق، پچھلے 8 ہفتے", "times": "کھیل کے لمحات", "days": "دن", "screen": "عام دن میں اسکرین کے منٹ (والدین کا اندازہ)",
        "questions": "ہمارے سوالات", "note": "یہ معلومات والدین نے نور ایپ میں دی ہیں۔ یہ طبی معائنہ نہیں ہے۔",
        "domain": {"ENG": "جڑنا", "COM": "بات چیت", "PLY": "کھیل", "DLS": "روزمرہ کام", "REG": "پرسکون جسم", "RDG": "کتاب اور گیت", "OUT": "حرکت"},
        "week": ["پیر", "منگل", "بدھ", "جمعرات", "جمعہ", "ہفتہ", "اتوار"],
    },
    "ur-Latn": {
        "title": "Doctor ya therapist ke liye maloomat", "sheet": "Yeh hafta", "child": "Bacha", "age": "Umar (saal:mah)",
        "raised": "Baat karne ke nukaat", "now": "Jo maharatein walidain dekhte hain", "next": "Jo abhi nazar nahin aayin", "none": "Kuch darj nahin.",
        "practice": "Ghar mein mashq, pichle 8 hafte", "times": "Khel ke lamhaat", "days": "Din", "screen": "Aam din mein screen ke minute (walidain ka andaza)",
        "questions": "Hamare sawalat", "note": "Yeh maloomat walidain ne Noor app mein di hain. Yeh tibbi muaina nahin hai.",
        "domain": {"ENG": "Judna", "COM": "Baat cheet", "PLY": "Khel", "DLS": "Rozmarra kaam", "REG": "Pursukoon jism", "RDG": "Kitab aur geet", "OUT": "Harkat"},
        "week": ["Peer", "Mangal", "Budh", "Jumerat", "Juma", "Hafta", "Itwaar"],
    },
}  # fmt: skip
CSS = """@font-face{font-family:'Noto Nastaliq Urdu';src:url(/fonts/noto-nastaliq-urdu-arabic-400.woff2)}
body{font-family:'Noto Nastaliq Urdu','Noto Sans',system-ui,sans-serif;margin:24px;line-height:1.7;color:#1f2a37}
:lang(ur){line-height:2.2}h1{font-size:1.4rem}h2{font-size:1.05rem;margin:1rem 0 .3rem;border-bottom:1px solid #ccc}
section{break-inside:avoid}.lines{height:120px;border-bottom:1px solid #999}footer{margin-top:24px;font-size:.85rem}"""


def page(title: str, body: str, locale: str, when: str) -> str:
    rtl = "rtl" if locale == "ur" else "ltr"
    return (
        f'<!doctype html><html lang="{locale}" dir="{rtl}"><head><meta charset="utf-8"><title>{escape(title)}</title>'
        f"<style>{CSS}</style></head><body><h1>{escape(title)}</h1><p><bdi>{when}</bdi></p>{body}"
        f"<footer>{TEXT[locale]['note']}</footer></body></html>"
    )
