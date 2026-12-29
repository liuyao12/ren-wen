from pathlib import Path
from io import BytesIO
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from scripts.pages_components import LULI, compose, digest, selection, source_file
from scripts.recover_pages_artifact import verify_run, VERIFICATION_STEPS


class ComponentsTest(unittest.TestCase):
    base, ui, data = "1"*40, "2"*40, "3"*40
    script = "assets/luli.js"
    content = b'[{"book_id":"jc","id":"a","person_id":"b","name":"test"}]'

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.site = Path(folder.name)
        self.files = {LULI: b"[]", self.script: b"original", "index.html": b"reader"}
        self.changes = {(self.ui, self.script): b"new JS", (self.data, LULI): self.content}

    def rebuild(self, base=None):
        for name, data in self.files.items():
            path = self.site / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
        return {"commit": base or self.base, "files": {k: digest(v) for k, v in self.files.items()}}

    def load(self, commit, name):
        return self.changes[commit, name]

    @patch("scripts.pages_components.time.sleep")
    @patch("scripts.pages_components.urlopen")
    def test_transient_failure_retries_same_pinned_file(self, get, sleep):
        get.side_effect = [HTTPError("url", 503, "Busy", {}, None), BytesIO(self.content)]
        self.assertEqual(source_file(self.data, LULI), self.content)
        self.assertEqual(get.call_args_list[0], get.call_args_list[1])
        sleep.assert_called_once_with(3)
        get.side_effect = HTTPError("url", 404, "Missing", {}, None)
        with self.assertRaises(HTTPError):
            source_file(self.data, LULI)
        self.assertEqual(get.call_count, 3)

    def test_both_release_orders_rebuild_from_pinned_content(self):
        for order in ("ui luli", "luli ui"):
            live = self.rebuild()
            for scope in order.split():
                paths, target = (self.script, self.ui) if scope == "ui" else ("", self.data)
                selected = selection(scope, paths)
                new = compose(self.site, self.rebuild(), live, scope, selected, target, self.load)
                self.assertEqual({k for k,v in new["files"].items() if live["files"][k] != v}, selected)
                self.assertEqual(new["baseCommit"], self.base)
                live = new
            self.assertEqual((self.site / self.script).read_bytes(), b"new JS")
            self.assertEqual((self.site / LULI).read_bytes(), self.content)
            full = compose(self.site, self.rebuild("4"*40), live, "full", set(), "4"*40, self.load)
            self.assertEqual(full["files"], live["files"])
            self.files[LULI] = self.content
            current = compose(self.site, self.rebuild(self.data), full, "full", set(), self.data, self.load)
            self.assertNotIn(LULI, current["componentSources"])
            self.files[LULI] = b"[]"

    def test_rejects_cross_scope_and_traversal(self):
        for scope, paths in [("ui", LULI), ("ui", ""), ("ui", "assets/../bad.js"), ("ui", "/a.html"),
                             ("ui", "data/book.js"), ("ui", "assets/scan.pdf"), ("full", "index.html"),
                             ("luli", self.script)]:
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                selection(scope, paths)
        self.assertEqual(selection("ui", "index.html assets/a.css assets/sub/x.js"),
                         {"index.html","assets/a.css","assets/sub/x.js"})

    def test_supported_index_sources(self):
        current = self.rebuild()
        for source in (b"jc", b"jz", b"dg1822", b"sx1862", b"sx1875", b"jn1783", b"jn1879", b"jn1885", b"cd1802",
                       b"xf1856", b"hjx1820", b"gz1849", b"gd1897", b"bg1850", b"mj1861", b"dw1835", b"jq1802", b"dc1844", b"shx1651", b"kx1682", b"yz1735", b"gdw1861", b"jq1816", b"dg1822nlc", b"jq1819", b"yn1889", b"gx1890h", b"dg1835h", b"dg1844h", b"gx1889h", b"bq1881",
                       b"gd1849", b"gd1894", b"gd1903", b"dg1832", b"dg1840", b"gd1873", b"gd1898", b"sd1651", b"hxb1789", b"tgjn"):
            with self.subTest(source=source):
                data = self.content.replace(b"jc", source)
                compose(self.site, self.rebuild(), current, "luli", {LULI}, self.data, lambda *_: data)
                self.assertEqual((self.site / LULI).read_bytes(), data)
        with self.assertRaises(ValueError):
            compose(self.site, self.rebuild(), current, "luli", {LULI}, self.data,
                    lambda *_: self.content.replace(b'"jc"', b'"unknown"'))

    def test_bad_index_and_unrelated_drift_fail_closed(self):
        for invalid in [b"[]", b'{"error":1}', b'[{"book_id":"jz"}]']:
            with self.assertRaises(ValueError):
                compose(self.site, self.rebuild(), self.rebuild(), "luli", {LULI}, self.data, lambda *_: invalid)
        live = self.rebuild()
        self.files["index.html"] = b"unrelated"
        with self.assertRaisesRegex(ValueError, "Unrequested"):
            compose(self.site, self.rebuild(), live, "ui", {self.script}, self.ui, self.load)

    def test_cannot_revert_or_silently_replace_ui(self):
        live = compose(self.site, self.rebuild(), self.rebuild(), "ui", {self.script}, self.ui, self.load)
        with self.assertRaisesRegex(ValueError, "Changed pinned"):
            compose(self.site, self.rebuild(), live, "luli", {LULI}, self.data, lambda *_: b"wrong")
        self.files[self.script] = b"conflict"
        with self.assertRaisesRegex(ValueError, "Reconcile"):
            compose(self.site, self.rebuild(), live, "full", set(), self.base, self.load)

    def test_component_cannot_modify_a_nested_chapter(self):
        live = compose(self.site, self.rebuild(), self.rebuild(), "ui", {self.script}, self.ui, self.load)
        chapter = self.site / "data/corpus/chapter/001.json"
        chapter.parent.mkdir(parents=True)
        chapter.write_bytes(b"changed chapter")
        with self.assertRaisesRegex(ValueError, "nested corpus"):
            compose(self.site, self.rebuild(), live, "luli", {LULI}, self.data, self.load)

    def test_recovery_still_requires_full_validation(self):
        repo = "liuyao12/ren-wen"
        run = dict(status="completed", event="workflow_dispatch", head_branch="main",
                   head_repository={"full_name": repo}, path=".github/workflows/pages.yml")
        jobs = [{"name": "validate" if step.startswith("Validate") else "deploy",
                 "steps": [{"name": step, "conclusion": "success"}]} for step in VERIFICATION_STEPS]
        verify_run(run, jobs, repo)
        with self.assertRaises(SystemExit):
            verify_run(run, [job for job in jobs if job["name"] == "deploy"], repo)
