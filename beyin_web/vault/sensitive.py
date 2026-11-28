# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Beyin's sensitive-folder rule (beyin_v3.py, SENSITIVE_WORDS): a note inside a folder whose name
carries a kasa-class word never enters Beyin's index or context, so it is not shown here either."""
from __future__ import annotations

import re
import unicodedata
from pathlib import PurePosixPath


SENSITIVE_WORDS = re.compile(
    r'(?:kasa|sifre|parola|kimlik|kimlig|finans|finansal|musteri|vergi|fatura|maas|ozel|gizli|gizlilik)'
    r'(?:ler|lar)?(?:i|im|in|imiz|leri|lari)?'
    r'|(?:private|secret|password|credential)s?'
)
_SENSITIVE_FOLD = str.maketrans({
    'ş': 's', 'ğ': 'g', 'ü': 'u', 'ö': 'o', 'ç': 'c', 'ı': 'i',
    'â': 'a', 'î': 'i', 'û': 'u',
})


def sensitive_fold(name: str) -> str:
    text = unicodedata.normalize('NFC', str(name)).replace('İ', 'i').replace('I', 'i').lower()
    return unicodedata.normalize('NFC', text.replace('\u0307', '')).translate(_SENSITIVE_FOLD)


def sensitive_name(name: str) -> bool:
    return any(SENSITIVE_WORDS.fullmatch(word) for word in re.findall(r'[^\W\d_]+', sensitive_fold(name)))


def sensitive_path(rel_path: str) -> bool:
    return any(sensitive_name(part) for part in PurePosixPath(rel_path.replace('\\', '/')).parts[:-1])
