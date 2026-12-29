"""合成 SHA256SUMS 与候选资产元数据；不读取本地或网络资源。"""

import hashlib
import unittest

from check_v022_increment_index import IndexValidationError, check_increment_index


BASE = tuple("res-android3060-part-a" + suffix for suffix in "abcdef")
LEGACY = "res-android3060-extra-190307.tar"
# 仅用于证明排序和追加行为，不是待发布文件名。
CANDIDATE = "res-android3060-extra-190308.tar"
OTHER = "other-release-file.txt"


def synthetic_digest(label):
    return hashlib.sha256(("synthetic index test: " + label).encode("ascii")).hexdigest()


def render(entries, binary_marker=False):
    separator = " *" if binary_marker else "  "
    return "".join(digest + separator + name + "\n" for name, digest in entries.items())


class IncrementIndexTests(unittest.TestCase):
    def setUp(self):
        self.old = {name: synthetic_digest(name) for name in (*BASE, LEGACY, OTHER)}
        self.digest = synthetic_digest(CANDIDATE)
        self.new = {**self.old, CANDIDATE: self.digest}
        self.metadata = dict(archive_name=CANDIDATE, archive_size=10240, archive_sha256=self.digest)

    def check(self, *, old=None, new=None, **metadata):
        return check_increment_index(
            render(self.old) if old is None else old,
            render(self.new) if new is None else new,
            **{**self.metadata, **metadata},
        )

    def test_accepts_standalone_append_with_both_download_syntaxes(self):
        # 下载器按文件名排序，不依赖 SHA256SUMS 行顺序。
        new = dict(reversed(list(self.new.items())))
        upper = {name: digest.upper() for name, digest in new.items()}
        old_text = "\n" + render(self.old)
        new_bytes = render(upper, binary_marker=True).replace("\n", "\r\n").encode("ascii")
        self.assertEqual(self.check(old=old_text, new=new_bytes, archive_sha256=self.digest.upper()),
                         CANDIDATE)

    def test_rejects_legacy_same_name_replacement(self):
        # 外层对照：旧包首次同名换摘要会漏更；独立新名可拉取。
        changed = synthetic_digest("replacement")
        for entries in (self.old, self.new):
            with self.subTest(append=CANDIDATE in entries):
                altered = {**entries, LEGACY: changed}
                with self.assertRaisesRegex(IndexValidationError, "更改了旧条目的摘要"):
                    self.check(new=render(altered))

    def test_requires_six_base_volumes_and_legacy_in_trusted_index(self):
        for name in (*BASE, LEGACY):
            with self.subTest(name=name), self.assertRaisesRegex(IndexValidationError, "旧清单缺少"):
                old = {k: v for k, v in self.old.items() if k != name}
                self.check(old=render(old))

    def test_rejects_removal_or_digest_change_of_any_old_entry(self):
        for name in (*BASE, LEGACY, OTHER):
            with self.subTest(name=name, change="remove"):
                with self.assertRaisesRegex(IndexValidationError, "缺少旧条目"):
                    self.check(new=render({k: v for k, v in self.new.items() if k != name}))
            with self.subTest(name=name, change="digest"):
                with self.assertRaisesRegex(IndexValidationError, "更改了旧条目的摘要"):
                    self.check(new=render({**self.new, name: synthetic_digest("changed")}))

    def test_rejects_exact_or_case_alias_duplicates_in_either_index(self):
        for name in (LEGACY, LEGACY.upper()):
            line = render({name: self.old[LEGACY]}, binary_marker=True)
            for side, entries in (("old", self.old), ("new", self.new)):
                with self.subTest(side=side, name=name):
                    with self.assertRaisesRegex(IndexValidationError, "重复"):
                        self.check(**{side: render(entries) + line})

    def test_rejects_path_and_filename_aliases_in_either_index(self):
        names = ("../" + LEGACY, "sub\\" + LEGACY, "C:" + LEGACY, LEGACY + ":ads",
                 "%2e%2e%2f" + LEGACY, LEGACY + ".", "..", "NUL.tar", "COM1.zip",
                 "file name.tar", "＊" + LEGACY)
        for name in names:
            for side, entries in (("old", self.old), ("new", self.new)):
                with self.subTest(side=side, name=name):
                    with self.assertRaises(IndexValidationError):
                        self.check(**{side: render({**entries, name: self.digest})})

    def test_rejects_ambiguous_or_malformed_sums_rows(self):
        for row in ("# comment", "g" * 64 + "  garbage.tar", self.digest[:63] + "  short.tar",
                    self.digest + " middle garbage.tar", self.digest + " **garbage.tar",
                    self.digest + "\u0085  garbage.tar", "\ufeff" + self.digest + "  garbage.tar"):
            with self.subTest(row_kind=len(row)), self.assertRaises(IndexValidationError):
                self.check(new=render(self.new) + row + "\n")

    def test_rejects_empty_append_or_more_than_one_addition(self):
        for proposed in (self.old, {**self.new, "other-new.tar": self.digest},
                         {**self.new, "res-android3060-extra-190309.tar": self.digest}):
            with self.subTest(added=len(proposed) - len(self.old)):
                with self.assertRaisesRegex(IndexValidationError, "只能新增一个"):
                    self.check(new=render(proposed))

    def test_rejects_non_numeric_or_non_increment_addition(self):
        for name in ("other-new.tar", "res-android3060-extra-190308.zip",
                     "res-android3060-extra-19x308.tar", "res-android3060-extra-190308.TAR"):
            with self.subTest(name=name), self.assertRaisesRegex(IndexValidationError, "命名"):
                self.check(new=render({**self.old, name: self.digest}), archive_name=name)

    def test_rejects_rollback_numeric_alias_or_wrong_download_order(self):
        for suffix in ("190306", "0190307", "1000000"):
            name = "res-android3060-extra-" + suffix + ".tar"
            with self.subTest(suffix=suffix), self.assertRaisesRegex(IndexValidationError, "包序"):
                self.check(new=render({**self.old, name: self.digest}), archive_name=name)

    def test_compares_order_against_all_old_increment_files(self):
        for suffix in ("1000000", "190309", "z"):
            name = "res-android3060-extra-" + suffix + ".tar"
            old = {**self.old, name: synthetic_digest(name)}
            with self.subTest(suffix=suffix), self.assertRaisesRegex(IndexValidationError, "包序"):
                self.check(old=render(old), new=render({**old, CANDIDATE: self.digest}))

    def test_rejects_inconsistent_candidate_metadata(self):
        cases = (
            ("文件名", dict(archive_name=LEGACY)),
            ("文件名", dict(archive_name=CANDIDATE.upper())),
            ("文件名", dict(archive_name="./" + CANDIDATE)),
            ("字节数", dict(archive_size=0)),
            ("字节数", dict(archive_size=-1)),
            ("字节数", dict(archive_size=True)),
            ("字节数", dict(archive_size="10240")),
            ("摘要", dict(archive_sha256=synthetic_digest("wrong"))),
            ("摘要", dict(archive_sha256="not a digest")),
        )
        for message, metadata in cases:
            with self.subTest(metadata=next(iter(metadata))), self.assertRaisesRegex(IndexValidationError, message):
                self.check(**metadata)

    def test_rejects_oversized_index(self):
        with self.assertRaisesRegex(IndexValidationError, "大小上限"):
            self.check(new=b"\n" * ((1 << 20) + 1))
