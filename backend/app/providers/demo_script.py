"""Demo scripts for the fake speech-to-text and the action-item pattern the fake LLM uses.

Each script exists in English and Vietnamese. The default script is the one tests rely on;
the others give demos some variety and are chosen with a script hint (see SCRIPT_HINT_SUFFIX).
Vietnamese text is written with unicode escapes to keep the source ASCII.
"""
# ruff: noqa: E501

import re
from dataclasses import dataclass

ACTION_RE = re.compile(
    r"\b(i will|i'll|we will|we'll|we need to|i can|t\u00f4i s\u1ebd|m\u00ecnh s\u1ebd|em s\u1ebd|anh s\u1ebd|ch\u1ecb s\u1ebd"
    r"|ch\u00fang ta c\u1ea7n)\b",
    re.IGNORECASE,
)

# A file named "<audio file name>.script" next to the audio holds the variant name.
SCRIPT_HINT_SUFFIX = ".script"
DEFAULT_VARIANT = "default"


@dataclass(frozen=True)
class DemoScript:
    """One fake conversation: the speaker number of each line and the lines per language."""

    speakers: tuple[int, ...]
    lines: dict[str, tuple[str, ...]]


SCRIPT_SPEAKERS = (1, 2, 1, 3, 2, 1, 3, 1)
SCRIPT: dict[str, tuple[str, ...]] = {
    "en": (
        "Welcome everyone, this is the {stem} meeting. Let us start with the release status.",
        "The release candidate is ready and the tests are passing.",
        "Great. Can we ship it this week?",
        "I will send the release note today.",
        "I'll fix the remaining login bug by Thursday.",
        "What about the customer demo on Friday?",
        "I will prepare the demo slides and share them tomorrow.",
        "Thanks all. We will meet again next week.",
    ),
    "vi": (
        "Ch\u00e0o m\u1ecdi ng\u01b0\u1eddi, \u0111\u00e2y l\u00e0 cu\u1ed9c h\u1ecdp {stem}. B\u1eaft \u0111\u1ea7u v\u1edbi t\u00ecnh tr\u1ea1ng b\u1ea3n ph\u00e1t h\u00e0nh nh\u00e9.",
        "B\u1ea3n ph\u00e1t h\u00e0nh th\u1eed \u0111\u00e3 s\u1eb5n s\u00e0ng v\u00e0 c\u00e1c b\u00e0i ki\u1ec3m tra \u0111\u1ec1u \u0111\u1ea1t.",
        "T\u1ed1t qu\u00e1. Tu\u1ea7n n\u00e0y m\u00ecnh c\u00f3 ph\u00e1t h\u00e0nh \u0111\u01b0\u1ee3c kh\u00f4ng?",
        "T\u00f4i s\u1ebd g\u1eedi ghi ch\u00fa ph\u00e1t h\u00e0nh trong h\u00f4m nay.",
        "Em s\u1ebd s\u1eeda l\u1ed7i \u0111\u0103ng nh\u1eadp c\u00f2n l\u1ea1i tr\u01b0\u1edbc th\u1ee9 N\u0103m.",
        "C\u00f2n bu\u1ed5i demo cho kh\u00e1ch h\u00e0ng v\u00e0o th\u1ee9 S\u00e1u th\u00ec sao?",
        "M\u00ecnh s\u1ebd chu\u1ea9n b\u1ecb slide demo v\u00e0 chia s\u1ebb v\u00e0o ng\u00e0y mai.",
        "C\u1ea3m \u01a1n m\u1ecdi ng\u01b0\u1eddi. Tu\u1ea7n sau ch\u00fang ta h\u1ecdp l\u1ea1i nh\u00e9.",
    ),
}

SCRIPTS: dict[str, DemoScript] = {
    DEFAULT_VARIANT: DemoScript(SCRIPT_SPEAKERS, SCRIPT),
    "weekly": DemoScript(
        (1, 2, 3, 1, 3, 1, 2, 1),
        {
            "en": (
                "Hi team, welcome to the weekly product sync. Let us start with last week's numbers.",
                "Sign-ups grew by twelve percent and the trial conversion is steady.",
                "Did the new pricing page change anything for the trial users?",
                "Early signs are good, but I will pull the full report on Thursday.",
                "Support tickets about exports went up, so we need to look at that.",
                "I'll talk to the support lead and summarize the top three complaints.",
                "Can we also review the roadmap for next month?",
                "Yes. I will add it to the agenda and we will meet again next Monday.",
            ),
            "vi": (
                "Ch\u00e0o c\u1ea3 nh\u00f3m, ch\u00e0o m\u1eebng \u0111\u1ebfn bu\u1ed5i h\u1ecdp s\u1ea3n ph\u1ea9m h\u1eb1ng tu\u1ea7n. M\u00ecnh b\u1eaft \u0111\u1ea7u v\u1edbi s\u1ed1 li\u1ec7u tu\u1ea7n tr\u01b0\u1edbc nh\u00e9.",
                "S\u1ed1 l\u01b0\u1ee3t \u0111\u0103ng k\u00fd t\u0103ng m\u01b0\u1eddi hai ph\u1ea7n tr\u0103m v\u00e0 t\u1ef7 l\u1ec7 chuy\u1ec3n \u0111\u1ed5i d\u00f9ng th\u1eed kh\u00e1 \u1ed5n \u0111\u1ecbnh.",
                "Trang gi\u00e1 m\u1edbi c\u00f3 thay \u0111\u1ed5i g\u00ec cho ng\u01b0\u1eddi d\u00f9ng th\u1eed kh\u00f4ng?",
                "D\u1ea5u hi\u1ec7u ban \u0111\u1ea7u kh\u00e1 t\u1ed1t, nh\u01b0ng t\u00f4i s\u1ebd l\u1ea5y b\u00e1o c\u00e1o \u0111\u1ea7y \u0111\u1ee7 v\u00e0o th\u1ee9 N\u0103m.",
                "S\u1ed1 phi\u1ebfu h\u1ed7 tr\u1ee3 v\u1ec1 xu\u1ea5t d\u1eef li\u1ec7u t\u0103ng l\u00ean, n\u00ean ch\u00fang ta c\u1ea7n xem l\u1ea1i ch\u1ed7 \u0111\u00f3.",
                "Em s\u1ebd trao \u0111\u1ed5i v\u1edbi tr\u01b0\u1edfng nh\u00f3m h\u1ed7 tr\u1ee3 v\u00e0 t\u00f3m t\u1eaft ba ph\u00e0n n\u00e0n ch\u00ednh.",
                "M\u00ecnh c\u00f3 th\u1ec3 xem l\u1ea1i l\u1ed9 tr\u00ecnh c\u1ee7a th\u00e1ng sau lu\u00f4n \u0111\u01b0\u1ee3c kh\u00f4ng?",
                "\u0110\u01b0\u1ee3c. M\u00ecnh s\u1ebd th\u00eam v\u00e0o ch\u01b0\u01a1ng tr\u00ecnh h\u1ecdp v\u00e0 th\u1ee9 Hai tu\u1ea7n sau ch\u00fang ta g\u1eb7p l\u1ea1i.",
            ),
        },
    ),
    "planning": DemoScript(
        (1, 2, 3, 2, 1, 3, 2, 1),
        {
            "en": (
                "Thanks for joining. Today we plan the next release and agree on the scope.",
                "The big items are the new onboarding flow and the export feature.",
                "Is the export feature realistic before the freeze date?",
                "I will check the estimates with the team and report back on Wednesday.",
                "We need to freeze the scope by Friday, otherwise the date moves.",
                "What about the migration work for the old accounts?",
                "I'll write the migration plan and share it for review.",
                "Good. Let us review the plan in the next planning meeting.",
            ),
            "vi": (
                "C\u1ea3m \u01a1n m\u1ecdi ng\u01b0\u1eddi \u0111\u00e3 tham gia. H\u00f4m nay m\u00ecnh l\u00ean k\u1ebf ho\u1ea1ch cho b\u1ea3n ph\u00e1t h\u00e0nh ti\u1ebfp theo v\u00e0 ch\u1ed1t ph\u1ea1m vi.",
                "Hai h\u1ea1ng m\u1ee5c l\u1edbn l\u00e0 lu\u1ed3ng l\u00e0m quen cho ng\u01b0\u1eddi d\u00f9ng m\u1edbi v\u00e0 t\u00ednh n\u0103ng xu\u1ea5t d\u1eef li\u1ec7u.",
                "T\u00ednh n\u0103ng xu\u1ea5t d\u1eef li\u1ec7u c\u00f3 k\u1ecbp tr\u01b0\u1edbc ng\u00e0y \u0111\u00f3ng b\u0103ng kh\u00f4ng?",
                "T\u00f4i s\u1ebd ki\u1ec3m tra l\u1ea1i \u01b0\u1edbc l\u01b0\u1ee3ng v\u1edbi nh\u00f3m v\u00e0 b\u00e1o c\u00e1o v\u00e0o th\u1ee9 T\u01b0.",
                "Ch\u00fang ta c\u1ea7n ch\u1ed1t ph\u1ea1m vi tr\u01b0\u1edbc th\u1ee9 S\u00e1u, n\u1ebfu kh\u00f4ng ng\u00e0y ph\u00e1t h\u00e0nh s\u1ebd l\u00f9i l\u1ea1i.",
                "C\u00f2n c\u00f4ng vi\u1ec7c chuy\u1ec3n \u0111\u1ed5i d\u1eef li\u1ec7u cho c\u00e1c t\u00e0i kho\u1ea3n c\u0169 th\u00ec sao?",
                "M\u00ecnh s\u1ebd vi\u1ebft k\u1ebf ho\u1ea1ch chuy\u1ec3n \u0111\u1ed5i v\u00e0 g\u1eedi m\u1ecdi ng\u01b0\u1eddi xem x\u00e9t.",
                "T\u1ed1t. Ch\u00fang ta xem l\u1ea1i k\u1ebf ho\u1ea1ch trong bu\u1ed5i l\u00ean k\u1ebf ho\u1ea1ch t\u1edbi nh\u00e9.",
            ),
        },
    ),
    "sprint": DemoScript(
        (2, 1, 3, 1, 3, 2, 3, 1),
        {
            "en": (
                "Good morning. Let us walk through the sprint goals and check capacity.",
                "Two people are out next week, so capacity is about seventy percent.",
                "Which tickets can we move to the next sprint?",
                "I can take the search ticket if someone reviews my pull request.",
                "I will review it on Monday morning.",
                "We need to split the reporting task, it is too big for one sprint.",
                "Do we still have the bug bash on Thursday?",
                "Yes. I'll send the calendar invite and the checklist today.",
            ),
            "vi": (
                "Ch\u00e0o bu\u1ed5i s\u00e1ng. M\u00ecnh c\u00f9ng xem l\u1ea1i m\u1ee5c ti\u00eau sprint v\u00e0 n\u0103ng l\u1ef1c c\u1ee7a nh\u00f3m nh\u00e9.",
                "Tu\u1ea7n sau c\u00f3 hai b\u1ea1n ngh\u1ec9 n\u00ean n\u0103ng l\u1ef1c ch\u1ec9 c\u00f2n kho\u1ea3ng b\u1ea3y m\u01b0\u01a1i ph\u1ea7n tr\u0103m.",
                "Nh\u1eefng phi\u1ebfu n\u00e0o c\u00f3 th\u1ec3 chuy\u1ec3n sang sprint sau?",
                "Em s\u1ebd nh\u1eadn phi\u1ebfu t\u00ecm ki\u1ebfm n\u1ebfu c\u00f3 ng\u01b0\u1eddi xem gi\u00fap y\u00eau c\u1ea7u h\u1ee3p nh\u1ea5t c\u1ee7a em.",
                "Anh s\u1ebd xem v\u00e0o s\u00e1ng th\u1ee9 Hai.",
                "Ch\u00fang ta c\u1ea7n t\u00e1ch vi\u1ec7c b\u00e1o c\u00e1o ra, n\u00f3 qu\u00e1 l\u1edbn cho m\u1ed9t sprint.",
                "Chi\u1ec1u th\u1ee9 N\u0103m m\u00ecnh v\u1eabn c\u00f3 bu\u1ed5i d\u00f2 l\u1ed7i ch\u1ee9?",
                "C\u00f3. T\u00f4i s\u1ebd g\u1eedi l\u1eddi m\u1eddi v\u00e0 danh s\u00e1ch ki\u1ec3m tra trong h\u00f4m nay.",
            ),
        },
    ),
    "design": DemoScript(
        (1, 2, 3, 2, 1, 3, 1, 2),
        {
            "en": (
                "Hello all. This review covers the new dashboard design and the mobile layout.",
                "The dashboard is clean, but the filters feel hidden on small screens.",
                "Can we move the filters into a bottom sheet on mobile?",
                "I will update the mockups with a bottom sheet by Tuesday.",
                "We need to test the contrast of the charts with the accessibility checklist.",
                "How long will the accessibility test take?",
                "I can run it tomorrow and write down the findings.",
                "Great, thanks. We will look at the final mockups next Thursday.",
            ),
            "vi": (
                "Xin ch\u00e0o m\u1ecdi ng\u01b0\u1eddi. Bu\u1ed5i duy\u1ec7t n\u00e0y b\u00e0n v\u1ec1 thi\u1ebft k\u1ebf b\u1ea3ng \u0111i\u1ec1u khi\u1ec3n m\u1edbi v\u00e0 b\u1ed1 c\u1ee5c tr\u00ean \u0111i\u1ec7n tho\u1ea1i.",
                "B\u1ea3ng \u0111i\u1ec1u khi\u1ec3n tr\u00f4ng g\u1ecdn, nh\u01b0ng b\u1ed9 l\u1ecdc h\u01a1i kh\u00f3 th\u1ea5y tr\u00ean m\u00e0n h\u00ecnh nh\u1ecf.",
                "M\u00ecnh c\u00f3 th\u1ec3 chuy\u1ec3n b\u1ed9 l\u1ecdc v\u00e0o m\u1ed9t b\u1ea3ng tr\u01b0\u1ee3t ph\u00eda d\u01b0\u1edbi tr\u00ean \u0111i\u1ec7n tho\u1ea1i kh\u00f4ng?",
                "T\u00f4i s\u1ebd c\u1eadp nh\u1eadt b\u1ea3n thi\u1ebft k\u1ebf v\u1edbi b\u1ea3ng tr\u01b0\u1ee3t tr\u01b0\u1edbc th\u1ee9 Ba.",
                "Ch\u00fang ta c\u1ea7n ki\u1ec3m tra \u0111\u1ed9 t\u01b0\u01a1ng ph\u1ea3n c\u1ee7a bi\u1ec3u \u0111\u1ed3 theo danh s\u00e1ch tr\u1ee3 n\u0103ng.",
                "Vi\u1ec7c ki\u1ec3m tra tr\u1ee3 n\u0103ng s\u1ebd m\u1ea5t bao l\u00e2u?",
                "Ch\u1ecb s\u1ebd ch\u1ea1y th\u1eed v\u00e0o ng\u00e0y mai v\u00e0 ghi l\u1ea1i k\u1ebft qu\u1ea3.",
                "Tuy\u1ec7t, c\u1ea3m \u01a1n m\u1ecdi ng\u01b0\u1eddi. Tu\u1ea7n sau ch\u00fang ta s\u1ebd xem b\u1ea3n thi\u1ebft k\u1ebf cu\u1ed1i c\u00f9ng.",
            ),
        },
    ),
}


def get_script(variant: str | None) -> DemoScript:
    """The named script; the default one for a missing or unknown name."""
    return SCRIPTS.get((variant or "").strip(), SCRIPTS[DEFAULT_VARIANT])
