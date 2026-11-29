# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import unicodedata
import unittest

from beyin_web.vault.sensitive import sensitive_fold, sensitive_name, sensitive_path


class SensitiveTests(unittest.TestCase):
    def test_sensitive_names(self) -> None:
        for name in (
            "Müşteriler", "MÜŞTERİLER", "Şifre", unicodedata.normalize("NFD", "Şifre"),
            "Ozel-Notlar", "2026 Vergi", "my-secrets", "kasa", "parolalar", "kimliğim",
            "finansal", "faturalar", "maaş", "ÖZEL", "gizli", "gizlilik", "private",
            "passwords", "credentials", "notlar_şifre_2026", "Finanslarım",
        ):
            with self.subTest(name=name):
                self.assertTrue(sensitive_name(name))

    def test_whole_word_matching(self) -> None:
        for name in ("Kasaba", "Gizemli", "Finansman", "notlar", "secretary", "privately", "", "123_456"):
            with self.subTest(name=name):
                self.assertFalse(sensitive_name(name))

    def test_turkish_and_normalisation_folding(self) -> None:
        for name in ("İIŞĞÜÖÇıÂÎÛ", unicodedata.normalize("NFD", "İIŞĞÜÖÇıÂÎÛ")):
            self.assertEqual(sensitive_fold(name), "iisguociaiu")
        self.assertEqual(sensitive_fold("i\u0307"), "i")

    def test_only_directory_parts_are_sensitive(self) -> None:
        for path in ("Müşteriler/acme.md", "notes/Finans/2026/x.md", "notes\\Şifre\\x.md",
                     unicodedata.normalize("NFD", "Müşteriler/acme.md")):
            with self.subTest(path=path):
                self.assertTrue(sensitive_path(path))
        for path in ("notes/maas-zammi.md", "Şifre.md", "notes/Finans.md", "Kasaba/x.md", "Finansman/x.md"):
            with self.subTest(path=path):
                self.assertFalse(sensitive_path(path))


if __name__ == "__main__":
    unittest.main()
