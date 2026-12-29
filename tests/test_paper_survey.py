"""Offline tests for the paper-survey skill scripts.

No network: S2 is replaced by a fake client, and every store lives in a temp
dir. Run alone with `python3 -m unittest tests/test_paper_survey.py -v`, or via
./tests/run.sh, which runs it as one section.
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import email.utils
import unittest
import urllib.error
from unittest import mock
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills/paper-survey/scripts"
sys.path.insert(0, str(SCRIPTS))

import atlas  # noqa: E402
import authors  # noqa: E402
import notes  # noqa: E402
import repos  # noqa: E402
import s2  # noqa: E402
import seed  # noqa: E402
import store  # noqa: E402
import trace  # noqa: E402
import worksheet  # noqa: E402


def rec(pid, title, year=2025, arxiv=None, cites=10, authors=("Ada Lovelace", "Alan Turing")):
    r = {"paperId": pid, "title": title, "year": year, "citationCount": cites,
         "authors": [{"name": a} for a in authors], "abstract": f"Abstract of {title}.",
         "externalIds": {"ArXiv": arxiv} if arxiv else {}}
    return r


def run(fn, argv, stdin=""):
    """Call a script's main with argv; return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    old_in = sys.stdin
    sys.stdin = io.StringIO(stdin)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fn(argv)
    finally:
        sys.stdin = old_in
    return code, out.getvalue(), err.getvalue()


class FakeS2:
    """Stands in for s2.S2: serves canned references/citations per paperId,
    plus batch lookups by 'ARXIV:<id>' and title matches."""
    refs: dict = {}
    cites: dict = {}
    by_arxiv: dict = {}
    by_title: dict = {}
    by_id: dict = {}      # lookup(): the id the human gave -> record
    hits: dict = {}       # search(): query -> records
    down: set = set()     # a paperId or query S2 stops answering for (rate limit)

    def __init__(self, *a, **k):
        self.key = "fake"

    def _answer(self, what):
        if what in self.down:
            raise s2.S2Error(f"exhausted retries for {what}")

    def references(self, pid, limit=1000):
        self._answer(pid)
        return iter(self.refs.get(pid, []))

    def citations(self, pid, limit=1000):
        self._answer(pid)
        return iter(self.cites.get(pid, []))

    def lookup(self, ident, fields=None):
        self._answer(ident)
        return self.by_id.get(ident)

    def search(self, query, limit=50, year=None):
        self._answer(query)
        return self.hits.get(query, [])

    def batch(self, ids, fields=None):
        return [self.by_arxiv[i.split(":", 1)[1]] for i in ids if i.split(":", 1)[1] in self.by_arxiv]

    def match(self, title, fields=None):
        return self.by_title.get(title)


class SurveyCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.d = self.tmp / "survey"
        run(store._main, ["init", str(self.d), "--question", "Q?", "--query", "q1",
                          "--field", "Setting:models", "--field", "Main result",
                          "--facet", "guarantee=lossless,lossy",
                          "--thread", "A:Alpha:first", "--thread", "B:Beta"])
        self._orig = trace.s2mod.S2
        trace.s2mod.S2 = FakeS2

    def tearDown(self):
        trace.s2mod.S2 = self._orig
        FakeS2.refs, FakeS2.cites, FakeS2.by_arxiv, FakeS2.by_title = {}, {}, {}, {}
        FakeS2.by_id, FakeS2.hits, FakeS2.down = {}, {}, set()
        shutil.rmtree(self.tmp)

    def seed(self, *recs, decision=None):
        papers = store.load_papers(self.d)
        for r in recs:
            node, _ = store.upsert(papers, r, role="seed", round=0)
            if decision:
                node["decision"], node["pass"] = decision, 1
        store.save_papers(self.d, papers)


class TestInitConfig(SurveyCase):
    def test_init_records_fields_facets_threads(self):
        meta = store.load_meta(self.d)
        self.assertEqual([f["name"] for f in meta["fields"]], ["Setting", "Main result"])
        self.assertEqual(meta["facets"], {"guarantee": ["lossless", "lossy"]})
        self.assertEqual(meta["threads"]["A"], {"name": "Alpha", "sub": "first"})

    def test_reinit_replaces_a_field_by_name(self):
        run(store._main, ["init", str(self.d), "--field", "Setting:hardware"])
        fields = store.load_meta(self.d)["fields"]
        self.assertEqual(sum(f["name"] == "Setting" for f in fields), 1)
        self.assertEqual(fields[-1]["help"], "hardware")


class TestTarget(SurveyCase):
    def test_target_is_stored_and_heads_every_worksheet_view(self):
        run(store._main, ["init", str(self.d), "--target", "Qwen3.5-35B-A3B (hybrid attention)"])
        self.assertEqual(store.load_meta(self.d)["target"], "Qwen3.5-35B-A3B (hybrid attention)")
        self.seed(rec("k1", "Keep paper about speculative experts"), decision="keep")
        for view in ("--frontier", "--compact", "--discarded", "--graph", "--keeps", "--core"):
            _, out, _ = run(worksheet.main, [str(self.d), view])
            self.assertTrue(out.startswith("# target: Qwen3.5-35B-A3B"), (view, out[:80]))

    def test_thread_keywords_validate_and_survive_reinit(self):
        code, _, err = run(store._main, ["init", str(self.d), "--thread-keywords", "Z=foo"])
        self.assertEqual(code, 1)
        self.assertIn("no thread 'Z'", err)
        run(store._main, ["init", str(self.d), "--thread-keywords", "B=hybrid, deltanet"])
        run(store._main, ["init", str(self.d), "--thread", "B:Beta:renamed"])
        self.assertEqual(store.load_meta(self.d)["threads"]["B"],
                         {"name": "Beta", "sub": "renamed", "keywords": ["hybrid", "deltanet"]})

    def test_stats_counts_discards_matching_thread_keywords(self):
        self.seed(rec("d1", "SpecLA: speculative decoding for hybrid linear attention"),
                  rec("d2", "Unrelated vision transformer pretraining study"), decision="discard")
        _, out, _ = run(store._main, ["stats", str(self.d)])
        self.assertNotIn("keywords match", out)
        run(store._main, ["init", str(self.d), "--thread-keywords", "B=hybrid,deltanet"])
        _, out, _ = run(store._main, ["stats", str(self.d)])
        self.assertIn("thread B keywords match 1 discarded paper(s)", out)
        self.assertIn("--discarded --keyword hybrid,deltanet", out)


class TestDedupe(SurveyCase):
    def test_same_arxiv_folds_into_alias(self):
        papers = {}
        a, new_a = store.upsert(papers, rec("p1", "Fast Thing One For Everybody", arxiv="2401.00001"))
        b, new_b = store.upsert(papers, rec("p2", "Fast Thing One (v2 retitled)", arxiv="2401.00001"))
        self.assertTrue(new_a)
        self.assertFalse(new_b)
        self.assertIs(a, b)
        self.assertEqual(a["aliases"], ["p2"])
        self.assertEqual(len(papers), 1)

    def test_same_long_title_and_year_folds(self):
        papers = {}
        store.upsert(papers, rec("p1", "Harder Tasks Need More Experts: Dynamic Routing"))
        _, is_new = store.upsert(papers, rec("p2", "Harder tasks need more experts - dynamic routing"))
        self.assertFalse(is_new)

    def test_short_titles_do_not_collide(self):
        papers = {}
        store.upsert(papers, rec("p1", "Mixture-of-Experts"))
        _, is_new = store.upsert(papers, rec("p2", "Mixture of Experts"))
        self.assertTrue(is_new)

    def test_trace_edges_use_canonical_id(self):
        self.seed(rec("k1", "Keep paper about speculative experts", arxiv="2402.00002"), decision="keep")
        self.seed(rec("x1", "Existing reference paper with long title", arxiv="2301.00009"))
        FakeS2.refs = {"k1": [rec("x2", "Existing reference paper, renamed", arxiv="2301.00009")]}
        code, _, _ = run(trace.main, [str(self.d), "--direction", "backward"])
        self.assertEqual(code, 0)
        self.assertIn(("k1", "x1"), store.load_edges(self.d))
        self.assertNotIn("x2", store.load_papers(self.d))

    def test_dupes_reports_legacy_pairs(self):
        papers = {"p1": {**store._node_from_s2(rec("p1", "A Long Enough Title For Matching", arxiv="2401.1")), "pass": 0},
                  "p2": {**store._node_from_s2(rec("p2", "Other title entirely different", arxiv="2401.1")), "pass": 0}}
        store.save_papers(self.d, papers)
        _, out, err = run(store._main, ["dupes", str(self.d)])
        self.assertIn("arxiv:2401.1", out)
        self.assertIn("1 duplicate group", err)


class TestFuzzyDupes(SurveyCase):
    def setUp(self):
        super().setUp()
        self.seed(rec("aa", "Speculative Verification: Exploiting Information Gain for Speculative Decoding", 2026),
                  rec("bb", "Speculative Verification: Exploiting Information Gain to Refine Speculative Decoding", 2025),
                  rec("cc", "Speculative Verification: Exploiting Information Gain to Refine Speculative Decoding!", 2021),
                  rec("dd", "A completely different paper about expert offloading", 2025))

    def test_reports_near_titles_in_adjacent_years_only(self):
        pairs = store.fuzzy_pairs(store.load_papers(self.d), 0.9)
        self.assertEqual([(a, b) for _, a, b in pairs], [("aa", "bb")])   # cc is 4 years off
        self.assertGreater(pairs[0][0], 0.9)

    def test_fuzzy_never_merges(self):
        code, out, err = run(store._main, ["dupes", str(self.d), "--fuzzy"])
        self.assertEqual(code, 0)
        self.assertIn("merge aa bb?", out)
        self.assertIn("1 fuzzy pair(s)", err)
        self.assertEqual(len(store.load_papers(self.d)), 4)
        code, _, err = run(store._main, ["dupes", str(self.d), "--fuzzy", "--merge"])
        self.assertEqual(code, 1)
        self.assertEqual(len(store.load_papers(self.d)), 4)

    def test_threshold(self):
        _, _, err = run(store._main, ["dupes", str(self.d), "--fuzzy", "--threshold", "0.99"])
        self.assertIn("0 fuzzy pair(s)", err)


BIB_HTML = """<ol class="ltx_biblist">
<li id="bib.bib1" class="ltx_bibitem ltx_bib_misc"><span class="ltx_tag">A (2024)</span>
<span class="ltx_bibblock"><span class="ltx_text ltx_bib_author">Z. Ankner</span></span>
<span class="ltx_bibblock"><span class="ltx_text ltx_bib_title">Hydra: sequentially-dependent draft heads</span>.</span>
<span class="ltx_bibblock">Note: <span class="ltx_text ltx_bib_note">arXiv preprint arXiv:2402.05109</span></span></li>
<li id="bib.bib2" class="ltx_bibitem"><span class="ltx_tag">Cai (2023)</span>
<span class="ltx_bibblock">Cai, T., and Dao, T.</span>
<span class="ltx_bibblock">Medusa: Simple framework for accelerating LLM generation &amp; more.</span>
<span class="ltx_bibblock">GitHub, 2023.</span></li>
<li id="bib.bib3" class="ltx_bibitem"><span class="ltx_tag">X</span>
<span class="ltx_bibblock">Someone.</span>
<span class="ltx_bibblock">An unindexed workshop paper title here.</span></li>
</ol>"""


class TestArxivFallback(SurveyCase):
    def setUp(self):
        super().setUp()
        self._fetch = trace.fetch_arxiv_html
        self.fetched = []
        trace.fetch_arxiv_html = lambda ax, cache: self.fetched.append(ax) or self.page
        self.page = BIB_HTML

    def tearDown(self):
        trace.fetch_arxiv_html = self._fetch
        super().tearDown()

    def test_parse_bibliography_both_styles(self):
        bib = trace.parse_bibliography(BIB_HTML)
        self.assertEqual(bib[0], {"title": "Hydra: sequentially-dependent draft heads", "arxiv": "2402.05109"})
        self.assertEqual(bib[1], {"title": "Medusa: Simple framework for accelerating LLM generation & more",
                                  "arxiv": None})

    def test_backward_trace_falls_back_to_arxiv_bibliography(self):
        self.seed(rec("k1", "SpecLA: speculative decoding for linear attention", arxiv="2607.16673"),
                  decision="keep")
        FakeS2.by_arxiv = {"2402.05109": rec("hy", "Hydra: Sequentially-Dependent Draft Heads")}
        FakeS2.by_title = {
            "Medusa: Simple framework for accelerating LLM generation & more":
                rec("me", "Medusa: Simple Framework for Accelerating LLM Generation & More"),
            "An unindexed workshop paper title here": rec("zz", "A wrong match S2 guessed for it"),
        }
        code, out, _ = run(trace.main, [str(self.d), "--direction", "backward"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.fetched, ["2607.16673"])
        self.assertEqual(store.load_edges(self.d), {("k1", "hy"), ("k1", "me")})   # zz rejected
        self.assertEqual(store.load_papers(self.d)["hy"]["discovered_via"], "arxiv_ref_of:k1")
        self.assertIn("1 source(s) had no S2 references: 1 recovered", out)
        t = store.load_meta(self.d)["traces"][-1]
        self.assertEqual((t["no_refs"], t["arxiv_recovered"]), (1, 1))

    def test_no_html_page_is_reported(self):
        self.seed(rec("k1", "SpecLA: speculative decoding for linear attention", arxiv="2607.16673"),
                  rec("k2", "A keep paper without any arXiv id at all"), decision="keep")
        self.page = None
        _, out, _ = run(trace.main, [str(self.d), "--direction", "backward"])
        self.assertIn("2 source(s) had no S2 references: 0 recovered", out)
        self.assertIn("2 still without backward edges", out)
        self.assertEqual(self.fetched, ["2607.16673"])                 # no id, no fetch

    def test_sources_with_s2_references_skip_the_fallback(self):
        self.seed(rec("k1", "Keep paper about speculative experts", arxiv="2402.00002"), decision="keep")
        FakeS2.refs = {"k1": [rec("r1", "Some referenced work with a title")]}
        _, out, _ = run(trace.main, [str(self.d), "--direction", "backward"])
        self.assertEqual(self.fetched, [])
        self.assertNotIn("no S2 references", out)


class TestMerge(SurveyCase):
    def setUp(self):
        super().setUp()
        papers = {
            "keep1": {**store._node_from_s2(rec("keep1", "Same Paper Under Two Ids For Testing", arxiv="2401.1")),
                      "decision": "discard", "pass": 1, "relevance": 1},
            "dup22": {**store._node_from_s2(rec("dup22", "Same paper under two ids, for testing", arxiv="2401.1")),
                      "decision": "keep", "pass": 2, "relevance": 5, "thread": "A"},
            "other": {**store._node_from_s2(rec("other", "An unrelated third paper title")), "pass": 1},
        }
        store.save_papers(self.d, papers)
        store.add_edges(self.d, [("other", "keep1"), ("other", "dup22"), ("dup22", "keep1")])

    def test_dupes_merge_keeps_best_triage_and_rewrites_edges(self):
        run(store._main, ["dupes", str(self.d), "--merge"])
        p = store.load_papers(self.d)
        self.assertEqual(set(p), {"dup22", "other"})          # keep-decision node wins
        self.assertEqual((p["dup22"]["pass"], p["dup22"]["relevance"]), (2, 5))
        self.assertEqual(p["dup22"]["aliases"], ["keep1"])
        self.assertEqual(store.load_edges(self.d), {("other", "dup22")})

    def test_manual_merge_by_prefix(self):
        code, out, _ = run(store._main, ["merge", str(self.d), "keep1", "dup2"])
        self.assertEqual(code, 0, out)
        p = store.load_papers(self.d)
        self.assertEqual(p["keep1"]["decision"], "keep")
        self.assertEqual(p["keep1"]["thread"], "A")
        self.assertEqual(store.load_edges(self.d), {("other", "keep1")})


class TestSaturation(SurveyCase):
    def stats(self):
        return run(store._main, ["stats", str(self.d)])[1]

    def test_zero_source_trace_records_no_round(self):
        self.seed(rec("k1", "Keep paper number one with title"), decision="keep")
        FakeS2.refs = {"k1": [rec("r1", "Some referenced work with a title")]}
        run(trace.main, [str(self.d), "--direction", "backward"])
        n = len(store.load_meta(self.d)["traces"])
        code, out, _ = run(trace.main, [str(self.d), "--direction", "backward"])
        self.assertEqual(code, 0)
        self.assertIn("No round recorded", out)
        self.assertEqual(len(store.load_meta(self.d)["traces"]), n)

    def test_legacy_zero_source_round_does_not_count(self):
        self.seed(rec("k1", "Keep paper number one with title"), decision="keep")
        meta = store.load_meta(self.d)
        meta["traces"] = [{"round": 1, "sources": 5}, {"round": 2, "sources": 0}]
        store.save_meta(self.d, meta)
        out = self.stats()
        self.assertNotIn("SATURATED", out)
        self.assertIn("converging: 1/2", out)

    def test_stalled_streak_says_so(self):
        self.seed(rec("k1", "Keep paper number one with title"), decision="keep")
        papers = store.load_papers(self.d)
        papers["k1"].update(traced_back=True, traced_fwd=True)
        store.save_papers(self.d, papers)
        meta = store.load_meta(self.d)
        meta["traces"] = [{"round": 1, "sources": 5}]
        store.save_meta(self.d, meta)
        out = self.stats()
        self.assertIn("stalled", out)
        self.assertNotIn("SATURATED", out)

    def test_hub_skip_is_marked_and_not_pending(self):
        self.seed(rec("k1", "Keep paper number one with title", cites=9000), decision="keep")
        meta = store.load_meta(self.d)
        meta["traces"] = [{"round": 1, "sources": 5}]
        store.save_meta(self.d, meta)
        run(trace.main, [str(self.d), "--max-cite", "400"])
        self.assertEqual(store.load_papers(self.d)["k1"]["hub_skipped"], 9000)
        self.assertIn("stalled", self.stats())

    def test_two_real_empty_rounds_saturate(self):
        self.seed(rec("k1", "Keep paper number one with title"), decision="keep")
        meta = store.load_meta(self.d)
        meta["traces"] = [{"round": 1, "sources": 5}, {"round": 2, "sources": 3}]
        store.save_meta(self.d, meta)
        self.assertIn("SATURATED", self.stats())

    def test_provenance_block(self):
        self.seed(rec("k1", "Keep paper number one with title"), decision="keep")
        _, out, _ = run(store._main, ["stats", str(self.d), "--provenance"])
        self.assertIn("- **Triage:**", out)
        self.assertIn("pass 1: 1", out)


class TestBulkTriage(SurveyCase):
    def setUp(self):
        super().setUp()
        self.seed(rec("aaaa1111", "First candidate paper title here"),
                  rec("aaaa2222", "Second candidate paper title here"),
                  rec("bbbb3333", "Third candidate on speculative decoding"))

    def test_set_many_applies_prefixes_and_threads(self):
        code, out, _ = run(store._main, ["set-many", str(self.d)],
                           "aaaa1 5 keep A\nbbbb 2 discard  # comment\n")
        self.assertEqual(code, 0, out)
        p = store.load_papers(self.d)
        self.assertEqual((p["aaaa1111"]["decision"], p["aaaa1111"]["thread"], p["aaaa1111"]["pass"]), ("keep", "A", 1))
        self.assertEqual(p["bbbb3333"]["decision"], "discard")

    def test_set_many_is_all_or_nothing(self):
        code, _, err = run(store._main, ["set-many", str(self.d)], "aaaa1 5 keep\naaaa 3 keep\n")
        self.assertEqual(code, 1)
        self.assertIn("ambiguous prefix", err)
        self.assertIsNone(store.load_papers(self.d)["aaaa1111"]["decision"])

    def test_set_many_rejects_bad_decision(self):
        code, _, err = run(store._main, ["set-many", str(self.d)], "aaaa1 5 keeep\n")
        self.assertEqual(code, 1)
        self.assertIn("keep|maybe|discard", err)

    def test_discard_rest_spares_title_matches_and_records_rule(self):
        code, out, _ = run(store._main, ["discard-rest", str(self.d), "--max-conn", "1",
                                         "--unless-title", "speculat"])
        self.assertEqual(code, 0)
        self.assertIn("discarded 2", out)
        p = store.load_papers(self.d)
        self.assertEqual(p["aaaa1111"]["decision"], "discard")
        self.assertIsNone(p["bbbb3333"]["decision"])
        rule = store.load_meta(self.d)["auto_rules"][0]
        self.assertEqual((rule["count"], rule["max_conn"]), (2, 1))

    def test_reviewed_discards_are_reported_as_reviewed(self):
        run(store._main, ["discard-rest", str(self.d), "--max-conn", "9", "--reviewed"])
        _, out, _ = run(store._main, ["stats", str(self.d), "--provenance"])
        self.assertIn("Title-reviewed bulk discards:** 3 papers", out)
        self.assertNotIn("without a per-paper read", out)

    def test_discard_rest_all_needs_reviewed(self):
        code, _, err = run(store._main, ["discard-rest", str(self.d), "--all"])
        self.assertEqual(code, 1)
        self.assertIn("needs --reviewed", err)
        code, _, err = run(store._main, ["discard-rest", str(self.d), "--all", "--reviewed", "--max-conn", "1"])
        self.assertEqual(code, 1)
        self.assertIn("exactly one of", err)
        self.assertEqual(len(store.frontier(store.load_papers(self.d))), 3)

    def test_discard_rest_all_clears_frontier_except_spared_titles(self):
        code, out, _ = run(store._main, ["discard-rest", str(self.d), "--all", "--reviewed",
                                         "--unless-title", "speculat"])
        self.assertEqual(code, 0, out)
        p = store.load_papers(self.d)
        self.assertEqual([r["paperId"] for r in store.frontier(p)], ["bbbb3333"])
        self.assertEqual(p["aaaa1111"]["triage_rule"], "discard-rest all (title-reviewed)")
        rule = store.load_meta(self.d)["auto_rules"][0]
        self.assertEqual((rule["all"], rule["count"], rule["reviewed"]), (True, 2, True))
        _, out, _ = run(store._main, ["stats", str(self.d), "--provenance"])
        self.assertIn("Title-reviewed bulk discards:** 2 papers", out)

    def test_discarded_worksheet_resurfaces_by_keyword(self):
        run(store._main, ["set-many", str(self.d)], "aaaa1 1 discard\nbbbb 1 discard\n")
        _, out, _ = run(worksheet.main, [str(self.d), "--discarded", "--keyword", "speculative"])
        self.assertIn("bbbb3333|", out)
        self.assertNotIn("aaaa1111|", out)

    def test_discard_rest_dry_run_writes_nothing(self):
        _, out, _ = run(store._main, ["discard-rest", str(self.d), "--max-conn", "0", "--dry-run"])
        self.assertIn("would discard 3", out)
        self.assertNotIn("auto_rules", store.load_meta(self.d))

    def test_compact_worksheet_lines_round_trip_into_set_many(self):
        _, out, _ = run(worksheet.main, [str(self.d), "--frontier", "--compact"])
        lines = [ln for ln in out.splitlines() if re.match(r"^[0-9a-f]{8}\|", ln)]
        self.assertEqual(len(lines), 3)
        decisions = "".join(f"{ln.split('|')[0]} 3 maybe\n" for ln in lines)
        code, _, _ = run(store._main, ["set-many", str(self.d)], decisions)
        self.assertEqual(code, 0)
        self.assertEqual(len(store.frontier(store.load_papers(self.d))), 0)


class TestNotes(SurveyCase):
    def make_note(self, body_fields, fm_extra=""):
        self.seed(rec("k1", "Keep paper about speculative experts", arxiv="2402.00002"), decision="keep")
        run(notes.main, [str(self.d)])
        # select by s2id: glob order is filesystem-dependent (it differed on CI)
        fp = next(f for f in sorted(store.notes_dir(self.d).glob("@*.md"))
                  if "s2id: k1\n" in f.read_text())
        t = fp.read_text()
        t = t.replace("pass: 1\n", "pass: 2\n").replace("thread: \n", "thread: A\n")
        t = t.replace("guarantee:   # one of: lossless | lossy\n", f"guarantee: lossy\n{fm_extra}")
        for name, val in body_fields.items():
            t = re.sub(rf"(- \*\*{re.escape(name)}\*\*[^\n]*?: )\n", rf"\g<1>{val}\n", t)
        fp.write_text(t)
        return fp

    def test_scaffold_has_configured_fields_and_facets(self):
        self.seed(rec("k1", "Keep paper about speculative experts"), decision="keep")
        run(notes.main, [str(self.d)])
        t = next(store.notes_dir(self.d).glob("@*.md")).read_text()
        self.assertIn("## Survey fields\n- **Setting** (models): \n- **Main result**: \n", t)
        self.assertIn("guarantee:   # one of: lossless | lossy", t)
        self.assertIn("thread: \n", t)

    def test_scaffold_hint_carries_facet_rule(self):
        run(store._main, ["init", str(self.d), "--facet-rule", "guarantee=Lossless means the output\n distribution is unchanged."])
        self.seed(rec("k1", "Keep paper about speculative experts"), decision="keep")
        run(notes.main, [str(self.d)])
        t = next(store.notes_dir(self.d).glob("@*.md")).read_text()
        self.assertIn("guarantee:   # one of: lossless | lossy. Lossless means the output distribution is unchanged.\n", t)
        code, _, err = run(store._main, ["init", str(self.d), "--facet-rule", "nope=x"])
        self.assertEqual(code, 1)
        self.assertIn("no facet 'nope'", err)

    def test_parse_note_reads_fields_and_strips_prompts(self):
        fp = self.make_note({"Setting": "Qwen3-30B on A100", "Main result": "1.3x TPOT"})
        t = fp.read_text().replace("- **Problem** — what problem, why it matters:",
                                   "- **Problem** — what problem, why it matters: Verify cost grows")
        fp.write_text(t)
        n = notes.parse_note(fp)
        self.assertEqual(n["fields"]["Setting"], "Qwen3-30B on A100")
        self.assertEqual(n["interrogation"]["Problem"], "Verify cost grows")
        self.assertEqual(n["fm"]["guarantee"], "lossy")

    def test_check_flags_empty_field_then_passes(self):
        self.make_note({"Setting": "Qwen3-30B on A100"})
        code, out, _ = run(notes.main, [str(self.d), "--check"])
        self.assertEqual(code, 1)
        self.assertIn("'Main result' is empty", out)
        fp = next(f for f in store.notes_dir(self.d).glob("@*.md") if "s2id: k1\n" in f.read_text())
        fp.write_text(fp.read_text().replace("- **Main result**: \n", "- **Main result**: 2x\n"))
        code, out, _ = run(notes.main, [str(self.d), "--check"])
        self.assertEqual(code, 0, out)

    def test_scaffold_by_repeated_id_prefix_is_all_or_nothing(self):
        self.seed(rec("k1aaaa", "Keep paper about speculative experts"),
                  rec("k2bbbb", "Second keep paper about other things"),
                  rec("k3cccc", "Third keep paper nobody asked for"), decision="keep")
        code, _, err = run(notes.main, [str(self.d), "--id", "k1", "--id", "zz"])
        self.assertEqual(code, 1)
        self.assertIn("not in graph: zz", err)
        self.assertEqual(list(store.notes_dir(self.d).glob("@*.md")), [])
        code, _, err = run(notes.main, [str(self.d), "--id", "k"])
        self.assertEqual(code, 1)
        self.assertIn("ambiguous prefix 'k'", err)
        code, _, _ = run(notes.main, [str(self.d), "--id", "k1", "--id", "k2"])
        self.assertEqual(code, 0)
        self.assertEqual(len(list(store.notes_dir(self.d).glob("@*.md"))), 2)

    def test_check_flags_bad_facet(self):
        fp = self.make_note({"Setting": "s", "Main result": "r"})
        fp.write_text(fp.read_text().replace("guarantee: lossy", "guarantee: lossyish"))
        _, out, _ = run(notes.main, [str(self.d), "--check"])
        self.assertIn("facet guarantee=lossyish", out)

    def test_sync_copies_pass_and_thread(self):
        self.make_note({"Setting": "s", "Main result": "r"})
        run(notes.main, [str(self.d), "--sync"])
        p = store.load_papers(self.d)["k1"]
        self.assertEqual((p["pass"], p["thread"]), (2, "A"))


class TestNotesSet(SurveyCase):
    def setUp(self):
        super().setUp()
        self.seed(rec("k1", "Keep paper about speculative experts"),
                  rec("k2", "Second keep paper about routing"), decision="keep")
        run(notes.main, [str(self.d)])
        self.keys = sorted(f.stem[1:] for f in store.notes_dir(self.d).glob("@*.md"))

    def text(self, key):
        return (store.notes_dir(self.d) / f"@{key}.md").read_text()

    def test_set_replaces_hint_line_and_appends_missing_field(self):
        k = self.keys[0]
        body_before = self.text(k).split("\n---\n", 1)[1]
        code, out, err = run(notes.main, ["set", str(self.d), k, "guarantee=lossy", "thread=A",
                                          "pass=2", "extra_note=see appendix B"])
        self.assertEqual(code, 0, err)
        t = self.text(k)
        self.assertIn("\nguarantee: lossy\n", t)
        self.assertNotIn("one of: lossless | lossy", t)
        self.assertIn("\nextra_note: see appendix B\n---\n", t)
        self.assertEqual(t.split("\n---\n", 1)[1], body_before)
        fm = notes.parse_note(store.notes_dir(self.d) / f"@{k}.md")["fm"]
        self.assertEqual((fm["guarantee"], fm["thread"], fm["pass"]), ("lossy", "A", "2"))

    def test_set_validates_facets_threads_and_writes_nothing_on_error(self):
        before = [self.text(k) for k in self.keys]
        code, _, err = run(notes.main, ["set", str(self.d)],
                           f"{self.keys[0]} guarantee=lossy thread=A\n"
                           f"@{self.keys[1]}.md guarantee=lossyish thread=Z pass=7\n"
                           "nosuchkey2026 pass=2\n"
                           f"{self.keys[0]} short='unbalanced\n")
        self.assertEqual(code, 1)
        self.assertIn("guarantee=lossyish not in", err)
        self.assertIn("thread=Z not in", err)
        self.assertIn("pass=7 not in", err)
        self.assertIn("no note @nosuchkey2026.md", err)
        self.assertIn("line 4: No closing quotation", err)
        self.assertEqual([self.text(k) for k in self.keys], before)

    def test_set_bulk_from_stdin(self):
        code, out, err = run(notes.main, ["set", str(self.d)],
                             f"# comment\n{self.keys[0]} guarantee=lossy short='Fast MoE'\n"
                             f"{self.keys[1]} guarantee=lossless\n")
        self.assertEqual(code, 0, err)
        self.assertIn("set 3 field(s) in 2 note(s)", out)
        self.assertIn("\nshort: Fast MoE\n", self.text(self.keys[0]))
        self.assertIn("\nguarantee: lossless\n", self.text(self.keys[1]))


class TestBrief(SurveyCase):
    def setUp(self):
        super().setUp()
        run(store._main, ["init", str(self.d), "--target", "Qwen3.5-35B-A3B",
                          "--facet-rule", "guarantee=Lossless iff the output distribution is exact."])
        self.seed(rec("k1", "Keep paper about speculative experts"),
                  rec("k2", "Second keep paper about routing"),
                  rec("k3", "Third keep paper on another thread"), decision="keep")
        run(store._main, ["set-many", str(self.d)], "k1 5 keep A\nk2 4 keep A\nk3 4 keep B\n")
        run(notes.main, [str(self.d)])
        self.key = {notes.parse_note(f)["fm"]["s2id"]: f.name for f in store.notes_dir(self.d).glob("@*.md")}

    def test_brief_fills_every_slot(self):
        code, out, err = run(notes.main, ["brief", str(self.d), "--thread", "A", "--focus", "batch sizes"])
        self.assertEqual(code, 0, err)
        self.assertNotIn("{{", out)
        self.assertIn("Survey question:\nQ?\nTarget: Qwen3.5-35B-A3B", out)
        self.assertIn("\nbatch sizes\n", out)
        self.assertIn(", ".join(sorted([self.key["k1"], self.key["k2"]])), out)
        self.assertNotIn(self.key["k3"], out)
        self.assertIn("`thread: A` (or another of\n   A, B ", out)
        self.assertIn("- `guarantee`: lossless | lossy. Lossless iff the output distribution is exact.", out)
        self.assertIn(str(store.notes_dir(self.d).resolve()), out)
        self.assertIn(f"scripts/notes.py {self.d.resolve()} --check", out)
        self.assertTrue(out.startswith("You are a deep-reader"))

    def test_brief_skips_deep_read_notes_and_drops_empty_focus(self):
        fp = store.notes_dir(self.d) / self.key["k1"]
        run(notes.main, ["set", str(self.d), fp.stem, "pass=2"])
        _, out, _ = run(notes.main, ["brief", str(self.d), "--thread", "A"])
        self.assertNotIn(self.key["k1"], out)
        self.assertIn(self.key["k2"], out)
        self.assertIn("Target: Qwen3.5-35B-A3B\n\nYour papers", out)

    def test_brief_errors(self):
        code, _, err = run(notes.main, ["brief", str(self.d), "--thread", "Z"])
        self.assertEqual(code, 1)
        self.assertIn("no thread 'Z'", err)
        run(notes.main, ["set", str(self.d)], "".join(f"{Path(n).stem} pass=2\n" for n in self.key.values()))
        code, _, err = run(notes.main, ["brief", str(self.d), "--thread", "B"])
        self.assertEqual(code, 1)
        self.assertIn("no notes below pass 2", err)


class TestAtlas(TestNotes):
    def build_two(self):
        self.seed(rec("k2", "Second keep paper about routing</script>", arxiv="2405.00003"), decision="keep")
        fp1 = self.make_note({"Setting": "s1", "Main result": "r1"})
        run(notes.main, [str(self.d)])
        fp2 = [f for f in store.notes_dir(self.d).glob("@*.md") if f != fp1][0]
        t = fp2.read_text().replace("pass: 1\n", "pass: 2\n").replace("thread: \n", "thread: B\n")
        fp2.write_text(t.replace("guarantee:   # one of: lossless | lossy\n", "guarantee: lossless\n"))
        store.add_edges(self.d, [("k2", "k1")])
        return fp1.stem[1:], fp2.stem[1:]

    def test_build_maps_threads_edges_months(self):
        k1, k2 = self.build_two()
        data, errors, _ = atlas.build(self.d, {"shape": {"facet": "guarantee", "map": {"lossy": "diamond"}}}, None)
        self.assertEqual(errors, [])
        self.assertEqual({p["key"]: p["thread"] for p in data["papers"]}, {k1: "A", k2: "B"})
        self.assertEqual(data["edges"], [(k2, k1)])
        self.assertEqual({p["key"]: p["month"] for p in data["papers"]}[k2], 5)
        self.assertEqual(data["shape"]["values"], ["lossless", "lossy"])

    def test_more_lanes_than_thread_colours_warns(self):
        self.build_two()                                   # two lanes
        with mock.patch.object(atlas, "THREAD_COLOURS", 1):
            code, _, err = run(atlas.main, [str(self.d)])
        self.assertEqual(code, 0, err)
        self.assertIn("2 threads but 1 thread colours", err)
        _, _, err = run(atlas.main, [str(self.d)])
        self.assertNotIn("thread colours", err)

    def test_filters_and_badge_validate_and_pass_through(self):
        self.build_two()
        cfg = {"filters": [{"facet": "guarantee", "label": "Output"}],
               "badge": {"facet": "guarantee", "map": {"lossy": "~"}}}
        data, errors, _ = atlas.build(self.d, cfg, None)
        self.assertEqual(errors, [])
        self.assertEqual(data["filters"][0]["values"], ["lossless", "lossy"])
        bad = {"filters": [{"facet": "nope"}], "badge": {"facet": "guarantee", "map": {"exactish": "x"}}}
        _, errors, _ = atlas.build(self.d, bad, None)
        self.assertEqual(len(errors), 2, errors)

    def test_possibilities_cards_validate_and_render_as_a_tab(self):
        k1, _ = self.build_two()
        cfg = {"cards": {"possibilities": [{"title": "Try X", "body": "Use `tool`", "refs": [k1]}]}}
        data, errors, _ = atlas.build(self.d, cfg, None)
        self.assertEqual(errors, [])
        self.assertEqual(data["cards"]["possibilities"][0]["title"], "Try X")
        bad = {"cards": {"possibilities": [{"title": "t", "body": "b", "refs": ["nope2026"]}]}}
        _, errors, _ = atlas.build(self.d, bad, None)
        self.assertEqual(errors, ["cards.possibilities[0]: unknown note key 'nope2026'"])
        page = atlas.render(data)
        self.assertIn('addTab("poss", "Possibilities"', page)

    def test_unknown_card_key_fails_the_build(self):
        self.build_two()
        cfg = {"cards": {"insights": [{"title": "t", "body": "b", "refs": ["nope2026"]}]}}
        _, errors, _ = atlas.build(self.d, cfg, None)
        self.assertTrue(any("nope2026" in e for e in errors))

    def test_bad_shape_value_fails_the_build(self):
        self.build_two()
        _, errors, _ = atlas.build(self.d, {"shape": {"facet": "guarantee", "map": {"exact": "circle"}}}, None)
        self.assertTrue(any("'exact'" in e for e in errors))

    def test_render_escapes_script_close_and_parses(self):
        self.build_two()
        code, out, err = run(atlas.main, [str(self.d)])
        self.assertEqual(code, 0, err)
        page = (self.d / "atlas.html").read_text()
        data_block = page.split("const DATA = ", 1)[1].split(";\n</script>", 1)[0]
        self.assertNotIn("</script", data_block)
        self.assertIn("routing<\\/script>", data_block)
        self.assertEqual(len(json.loads(data_block)["papers"]), 2)
        if shutil.which("node"):
            js = "\n".join(re.findall(r"<script>(.*?)</script>", page, re.S))
            jf = self.tmp / "atlas.js"
            jf.write_text(js)
            r = subprocess.run(["node", "--check", str(jf)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_no_threads_is_an_error(self):
        meta = store.load_meta(self.d)
        meta.pop("threads")
        store.save_meta(self.d, meta)
        _, errors, _ = atlas.build(self.d, {}, None)
        self.assertIn("no threads", errors[0])

    def test_short_label(self):
        self.assertEqual(atlas.short_label("EAGLE-3: Scaling up inference"), "EAGLE-3")
        self.assertEqual(atlas.short_label("Mixtral of Experts"), "Mixtral of Experts")
        self.assertLessEqual(len(atlas.short_label("Fast Inference from Transformers via Speculative Decoding")), 22)


class TestAuthors(unittest.TestCase):
    def test_label_propagation_is_deterministic_and_splits_weak_ties(self):
        w = {"a": {"b": 1, "c": 1}, "b": {"a": 1, "c": 1}, "c": {"a": 1, "b": 1, "d": 0.05},
             "d": {"c": 0.05, "e": 1, "f": 1}, "e": {"d": 1, "f": 1}, "f": {"d": 1, "e": 1}}
        lab = authors.label_propagation(sorted(w), w)
        self.assertEqual(lab, authors.label_propagation(sorted(w, reverse=True), w))
        self.assertEqual(len({lab[x] for x in "abc"}), 1)
        self.assertEqual(len({lab[x] for x in "def"}), 1)
        self.assertNotEqual(lab["a"], lab["d"])

    def build(self, **kw):
        team = {"w1": ["a", "b", "x1"], "w2": ["a", "b"], "w3": ["c", "d"], "w4": ["c", "e"]}
        evidence = {"p1": team["w1"], "p2": team["w2"], "p3": team["w3"], "p4": team["w4"],
                    "o1": ["c", "d"], "o2": ["a", "z"], "o3": ["e", "y"], "o4": ["e", "y"], "o5": ["c", "e"]}
        key_of = {"p1": "w1", "p2": "w2", "p3": "w3", "p4": "w4"}
        names = {"a": "Ada Lovelace", "b": "Alan Turing", "c": "Grace Hopper", "d": "Edsger Dijkstra",
                 "e": "Grace  Hopper", "x1": "Solo Author", "z": "Z", "y": "Y"}
        info = {pid: {"title": pid, "year": 2025, "decision": "discard", "cites": 1} for pid in evidence}
        args = dict(team=team, evidence=evidence, names=names, profiles={},
                    thread_of={"w1": "A", "w2": "A", "w3": "B", "w4": "B"}, key_of=key_of, info=info)
        args.update(kw)
        return authors.build(**args)

    def test_groups_from_store_evidence(self):
        data = self.build()
        labs = {tuple(sorted(g["members"])): g for g in data["groups"]}
        self.assertIn(("a", "b"), labs)
        g = labs[("a", "b")]
        self.assertEqual((g["works"], g["thread"], g["other"]["count"]), (["w1", "w2"], "A", 1))
        self.assertEqual(g["extended"], ["x1"])                  # one-paper author joins the core
        self.assertEqual(data["people"]["x1"]["group"], g["id"])
        self.assertTrue(data["people"]["c"]["core"])              # 3 evidence papers
        self.assertEqual(data["ungrouped"], [])

    def test_identity_flags(self):
        data = self.build(profiles={"a": {"name": "Augusta King", "paperCount": 900, "hIndex": 10}})
        self.assertIn("900 papers at h-index 10", data["people"]["a"]["merge"])
        self.assertIn("named 'Augusta King'", data["people"]["a"]["merge"])
        # e: {p4, o5} with c and {o3, o4} with y share no one but e
        self.assertIn("split into 2 co-author sets", data["people"]["e"]["merge"])
        self.assertIn("same name as S2 id c", data["people"]["e"]["split"])
        self.assertIsNone(data["people"]["b"]["merge"])

    def test_cached_authors_reads_every_response_shape(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            (tmp / ".cache").mkdir()
            au = [{"authorId": "1", "name": "Ada"}]
            (tmp / ".cache/a.json").write_text(json.dumps({"data": [{"paperId": "P1", "authors": au}]}))
            (tmp / ".cache/b.json").write_text(json.dumps({"data": [{"citedPaper": {"paperId": "P2", "authors": au}}]}))
            (tmp / ".cache/c.json").write_text(json.dumps([{"paperId": "ALIAS3", "authors": au}, None]))
            (tmp / ".cache/d.json").write_text("not json")
            got = authors.cached_authors(tmp, {"P1": "P1", "P2": "P2", "ALIAS3": "P3"})
            self.assertEqual(sorted(got), ["P1", "P2", "P3"])
        finally:
            shutil.rmtree(tmp)


class TestAtlasGroups(TestAtlas):
    def write_cache(self):
        (self.d / ".cache").mkdir(exist_ok=True)
        rows = [{"paperId": "k1", "authors": [{"authorId": "1", "name": "Ada Lovelace"}, {"authorId": "2", "name": "Alan Turing"}]},
                {"paperId": "k2", "authors": [{"authorId": "1", "name": "Ada Lovelace"}, {"authorId": "3", "name": "Grace Hopper"}]}]
        (self.d / ".cache/x.json").write_text(json.dumps({"data": rows}))

    def test_authors_cli_offline_feeds_the_atlas(self):
        k1, k2 = self.build_two()
        self.write_cache()
        code, out, err = run(authors.main, [str(self.d), "--offline"])
        self.assertEqual(code, 0, err)
        self.assertIn("2 works, 3 authors, 1 groups", out)
        data, errors, _ = atlas.build(self.d, {}, None)
        self.assertEqual(errors, [])
        self.assertEqual(data["groups"][0]["works"], sorted([k1, k2]))
        self.assertEqual({p["key"]: p["people"] for p in data["papers"]}[k1], ["1", "2"])
        self.assertEqual(set(data["people"]["2"]), {"name", "works", "group"})   # one-paper: trimmed
        self.assertTrue(data["people"]["1"]["core"])
        self.assertNotIn("Research groups", "\n".join(atlas.missing_views(data)))

    def test_missing_views_name_each_gap(self):
        self.build_two()
        data, _, _ = atlas.build(self.d, {"cards": {"insights": [{"title": "t", "body": "b"}]}}, None)
        gaps = "\n".join(atlas.missing_views(data))
        self.assertNotIn("Insights", gaps)
        for title in ("How the state of the art moved", "Open questions", "Possibilities",
                      "Methods & benchmarks", "Research groups: run `authors.py DIR`"):
            self.assertIn(title, gaps)

    def test_page_assembles_every_module_in_order(self):
        page = atlas.assemble()
        self.assertNotIn("/*ATLAS_CSS*/", page)
        self.assertNotIn("/*ATLAS_JS*/", page)
        marks = ["// Atlas modules share one scope", "// ---------- timeline", "// ---------- detail",
                 "// ---------- card tabs", "// ---------- research groups", "build(); select(state.sel)"]
        at = [page.index(m) for m in marks]
        self.assertEqual(at, sorted(at))
        self.assertIn(".gview{", page)

    def test_timeline_controls_multi_select_and_pin_lanes(self):
        page = atlas.assemble()
        self.assertIn('<span id="shapeSel"></span>', page)                 # facet filters are checkbox menus
        self.assertNotIn('<select id="filter-', page)
        self.assertIn("multiSelect($(\"#shapeSel\")", page)
        self.assertIn("state.filters[f].has(p.facets[f])", page)
        # lane names: a column beside the scroller, not inside it, so scrolling never moves them
        self.assertIn('<svg id="tlpin" aria-hidden="true"></svg><div class="scroller" id="scroller">', page)
        self.assertIn("wrapText(THREADS[t].name", page)                   # long names wrap, never crop
        self.assertIn('"viewBox", PINW + " 0 " + (WD - PINW)', page)     # width grows to fit labels

    def test_built_page_with_groups_parses(self):
        self.build_two()
        self.write_cache()
        run(authors.main, [str(self.d), "--offline"])
        code, out, err = run(atlas.main, [str(self.d)])
        self.assertEqual(code, 0, err)
        self.assertIn("1 research groups", out)
        page = (self.d / "atlas.html").read_text()
        self.assertEqual(len(atlas.page_data(self.d / "atlas.html")["groups"]), 1)
        if shutil.which("node"):
            js = "\n".join(re.findall(r"<script>(.*?)</script>", page, re.S))
            jf = self.tmp / "atlas.js"
            jf.write_text(js)
            r = subprocess.run(["node", "--check", str(jf)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_diff_reports_changed_sections(self):
        k1, _ = self.build_two()
        run(atlas.main, [str(self.d), "--out", str(self.tmp / "a.html")])
        (self.d / "atlas.json").write_text(json.dumps({"cards": {"possibilities": [{"title": "t", "body": "b", "refs": [k1]}]}}))
        run(atlas.main, [str(self.d), "--out", str(self.tmp / "b.html")])
        _, out, _ = run(atlas.main, ["--diff", str(self.tmp / "a.html"), str(self.tmp / "b.html")])
        self.assertIn("cards.possibilities: 0 → 1 item(s)", out)
        self.assertNotIn("papers:", out)
        _, out, _ = run(atlas.main, ["--diff", str(self.tmp / "a.html"), str(self.tmp / "a.html")])
        self.assertEqual(out.strip(), "no data changes")


SUMMARY_MD = """# Survey

## Possibilities the survey opens

None tested.

1. **Try the cheap baseline.** Gain correction `@smith2025foo` first.
2. **A slim verifier.** Fewer experts
   per token, escalate the rest.

## Open questions (what is still moving)

1. Divergence on one harness. Nobody has done it.
2. Batch regime: untested above 16.

## Map
"""


class TestImportSummary(SurveyCase):
    def test_summary_lists_parse_titles_bodies_refs(self):
        got = atlas.summary_lists(SUMMARY_MD)
        self.assertEqual(got["possibilities"][0], {"title": "Try the cheap baseline",
                                                   "body": "Gain correction `@smith2025foo` first.", "refs": ["smith2025foo"]})
        self.assertEqual(got["possibilities"][1]["body"], "Fewer experts per token, escalate the rest.")
        self.assertEqual([c["title"] for c in got["open"]], ["Divergence on one harness", "Batch regime"])

    def test_import_fills_empty_sections_keeps_written_ones(self):
        (self.d / "SUMMARY.md").write_text(SUMMARY_MD)
        cfg = self.d / "atlas.json"
        cfg.write_text(json.dumps({"title": "T", "cards": {"open": [{"title": "mine", "body": "kept"}]}}))
        code, out, _ = run(atlas.main, [str(self.d), "--import-summary"])
        self.assertEqual(code, 0)
        c = json.loads(cfg.read_text())
        self.assertEqual(c["title"], "T")
        self.assertEqual(c["cards"]["open"], [{"title": "mine", "body": "kept"}])
        self.assertEqual(len(c["cards"]["possibilities"]), 2)
        c["cards"]["possibilities"][1]["refs"] = ["handref"]
        cfg.write_text(json.dumps(c))
        run(atlas.main, [str(self.d), "--import-summary", "--force"])
        c = json.loads(cfg.read_text())
        self.assertEqual(len(c["cards"]["open"]), 2)
        self.assertEqual(c["cards"]["possibilities"][1]["refs"], ["handref"])   # hand refs survive


class TestNotesFind(SurveyCase):
    def test_find_by_short_title_and_key(self):
        self.seed(rec("k1", "VIA-SD: Verification via Intra-Model Routing"),
                  rec("k2", "Beyond Expert Rankings: contrast calibration"), decision="keep")
        run(notes.main, [str(self.d)])
        k2 = next(f.stem for f in store.notes_dir(self.d).glob("@*.md") if "s2id: k2\n" in f.read_text())
        run(notes.main, ["set", str(self.d), k2, "short=NatScale"])
        code, out, _ = run(notes.main, ["find", str(self.d), "via-sd", "NatScale"])
        self.assertEqual(code, 0)
        self.assertRegex(out, r"via-sd:\n  lovelace2025sd ")
        self.assertIn(f"NatScale:\n  {k2[1:]} ", out)
        code, out, _ = run(notes.main, ["find", str(self.d), "nothing-like-this"])
        self.assertEqual(code, 1)
        self.assertIn("no match", out)


class TestMustInclude(SurveyCase):
    def stats(self):
        return run(store._main, ["stats", str(self.d)])[1]

    def test_seed_by_id_records_the_paper_and_names_one_s2_lacks(self):
        FakeS2.by_id = {"2606.13705": rec("m1", "When can one neuron fix repetition loops")}
        code, out, _ = run(seed.main, [str(self.d), "--id", "2606.13705", "--id", "2601.22484"])
        self.assertEqual(code, 0)
        self.assertIn("not in S2: 2601.22484", out)
        self.assertEqual(store.load_meta(self.d)["must_include"],
                         {"2606.13705": "m1", "2601.22484": None})
        self.assertIn("m1", store.load_papers(self.d))
        self.assertIn("must-include not in S2: 2601.22484", self.stats())
        self.assertIn("not in S2: 2601.22484", run(store._main, ["stats", str(self.d), "--provenance"])[1])

    def test_a_rule_never_discards_a_must_include(self):
        FakeS2.by_id = {"2606.13705": rec("m1", "When can one neuron fix repetition loops")}
        run(seed.main, [str(self.d), "--id", "2606.13705"])
        self.seed(rec("x1", "An unrelated frontier paper with a title"))
        code, out, _ = run(store._main, ["discard-rest", str(self.d), "--all", "--reviewed"])
        self.assertEqual(code, 0)
        papers = store.load_papers(self.d)
        self.assertEqual(papers["x1"]["decision"], "discard")
        self.assertIsNone(papers["m1"]["decision"])
        self.assertIn("1 stay on the frontier", out)

    def test_stats_flags_a_discarded_must_include_through_a_merge(self):
        FakeS2.by_id = {"2606.13705": rec("m1", "When can one neuron fix repetition loops")}
        run(seed.main, [str(self.d), "--id", "2606.13705"])
        self.seed(rec("m2", "A second record of the very same neuron paper"))
        run(store._main, ["merge", str(self.d), "m2", "m1"])
        self.assertNotIn("must-include", self.stats())
        run(store._main, ["set", str(self.d), "m2", "--decision", "discard"])
        self.assertIn("must-include discarded: 2606.13705", self.stats())
        self.assertIn("1 paper(s) named by id; discarded: 2606.13705",
                      run(store._main, ["stats", str(self.d), "--provenance"])[1])

    def test_two_spellings_of_one_paper_count_once(self):
        FakeS2.by_id = {i: rec("m1", "When can one neuron fix repetition loops")
                        for i in ("2606.13705", "arXiv:2606.13705")}
        run(seed.main, [str(self.d), "--id", "2606.13705", "--id", "arXiv:2606.13705"])
        self.assertIn("1 paper(s) named by id", run(store._main, ["stats", str(self.d), "--provenance"])[1])

    def test_seed_needs_a_query_or_an_id(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            seed.main([str(self.d)])


class TestInterrupted(SurveyCase):
    """S2 stops answering part-way: what is done is kept, the same command resumes."""

    def test_seed_saves_what_it_has_and_names_the_rest(self):
        FakeS2.hits = {"q1": [rec("a1", "First seeded paper with a long title")],
                       "q3": [rec("a3", "Third seeded paper with a long title")]}
        FakeS2.down = {"q2"}
        code, _, err = run(seed.main, [str(self.d), "--query", "q1", "--query", "q2", "--query", "q3",
                                       "--limit", "30", "--year", "2019-"])
        self.assertEqual(code, 1)
        self.assertEqual(set(store.load_papers(self.d)), {"a1"})
        self.assertIn(f"seed.py {self.d} --query q2 --query q3 --limit 30 --year 2019-", err)
        self.assertNotIn("q2", store.load_meta(self.d)["seed_queries"])

    def test_seed_stopped_on_an_id_leaves_it_and_the_queries_for_the_rerun(self):
        FakeS2.by_id = {"2606.13705": rec("m1", "When can one neuron fix repetition loops")}
        FakeS2.down = {"2606.13705"}
        code, _, err = run(seed.main, [str(self.d), "--id", "2606.13705", "--query", "q1"])
        self.assertEqual(code, 1)
        self.assertIn("--id 2606.13705 --query q1 --limit 40", err)
        self.assertNotIn("2606.13705", store.load_meta(self.d)["must_include"])

    def test_an_id_s2_refuses_does_not_block_the_queries(self):
        FakeS2.hits = {"q1": [rec("a1", "First seeded paper with a long title")]}
        with mock.patch.object(FakeS2, "lookup", side_effect=s2.S2Error("HTTP 400", code=400)):
            code, _, err = run(seed.main, [str(self.d), "--id", "not an id", "--query", "q1"])
        self.assertEqual(code, 1)
        self.assertIn("refused: --id 'not an id': HTTP 400", err)
        self.assertIn("a1", store.load_papers(self.d))

    def test_trace_resumes_the_same_round(self):
        self.seed(rec("k1", "Keep paper number one with title"),
                  rec("k2", "Keep paper number two with title"), decision="keep")
        FakeS2.refs = {"k1": [rec("r1", "Some referenced work with a title")],
                       "k2": [rec("r2", "Another referenced work with a title")]}
        FakeS2.cites = {"k1": [rec("c1", "A citing work with quite a long title")]}
        FakeS2.down = {"k2"}
        code, out, _ = run(trace.main, [str(self.d)])
        self.assertEqual(code, 1)
        self.assertIn("Re-run to resume", out)
        meta = store.load_meta(self.d)
        self.assertEqual(meta["traces"], [])
        self.assertEqual(set(meta["trace_partial"]["finished"]), {"k1:backward", "k1:forward"})
        self.assertIn("r1", store.load_papers(self.d))       # k1's finished work is kept
        self.assertIn(("k1", "r1"), store.load_edges(self.d))

        FakeS2.down = set()
        code, out, _ = run(trace.main, [str(self.d)])
        self.assertEqual(code, 0)
        meta = store.load_meta(self.d)
        self.assertNotIn("trace_partial", meta)
        (t,) = meta["traces"]
        self.assertEqual((t["round"], t["sources"], t["skipped"]), (1, 2, 0))
        self.assertEqual((t["discovered"], t["new"], t["edges_added"]), (3, 3, 3))
        self.assertEqual(store.load_papers(self.d)["r2"]["round"], 1)

    def two_keeps_one_down(self):
        self.seed(rec("k1", "Keep paper number one with title"),
                  rec("k2", "Keep paper number two with title"), decision="keep")
        FakeS2.refs = {"k1": [rec("r1", "Some referenced work with a title")],
                       "k2": [rec("r2", "Another referenced work with a title")]}
        FakeS2.down = {"k2"}

    def test_a_forced_resume_counts_each_source_once(self):
        self.two_keeps_one_down()
        argv = [str(self.d), "--force", "--direction", "backward"]
        self.assertEqual(run(trace.main, argv)[0], 1)
        FakeS2.down = set()
        self.assertEqual(run(trace.main, argv)[0], 0)
        (t,) = store.load_meta(self.d)["traces"]
        self.assertEqual((t["sources"], t["discovered"], t["new"], t["saturation"]), (2, 2, 2, 0.0))

    def test_a_resume_with_another_direction_keeps_the_round_straight(self):
        self.two_keeps_one_down()
        self.assertEqual(run(trace.main, [str(self.d), "--direction", "backward"])[0], 1)
        FakeS2.down = set()
        self.assertEqual(run(trace.main, [str(self.d)])[0], 0)       # both directions now
        (t,) = store.load_meta(self.d)["traces"]
        self.assertEqual((t["sources"], t["skipped"], t["discovered"]), (2, 0, 2))

    def test_a_run_with_nothing_left_still_closes_the_unfinished_round(self):
        self.seed(rec("k1", "Keep paper number one with title"), decision="keep")
        FakeS2.refs = {"k1": [rec("r1", "Some referenced work with a title")]}
        with mock.patch.object(FakeS2, "citations", side_effect=s2.S2Error("exhausted")):
            self.assertEqual(run(trace.main, [str(self.d)])[0], 1)
        code, out, _ = run(trace.main, [str(self.d), "--direction", "backward"])
        self.assertEqual(code, 0)
        meta = store.load_meta(self.d)
        self.assertNotIn("trace_partial", meta)
        self.assertEqual([(t["round"], t["sources"], t["new"]) for t in meta["traces"]], [(1, 1, 1)])


class TestS2Key(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        gate = mock.patch.object(s2, "RATE_FILE", self.tmp / "s2" / "next_request")
        gate.start()
        self.addCleanup(gate.stop)
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_every_client_takes_its_turn_at_one_gate(self):
        a, b = s2.S2(delay=5), s2.S2(delay=5)       # two processes, one gate file
        with mock.patch("time.sleep") as nap:
            a._gate()
            b._gate()
            self.assertEqual(len(nap.call_args_list), 1)
            self.assertAlmostEqual(nap.call_args[0][0], 5, delta=0.5)
            a._gate(hold=40)                         # a 429 seen by one...
            nap.reset_mock()
            b._gate()                                # ...is waited out by the other
            self.assertAlmostEqual(nap.call_args[0][0], 40, delta=0.5)

    def test_a_stale_gate_time_is_not_waited_out(self):
        s2.RATE_FILE.parent.mkdir(parents=True)
        s2.RATE_FILE.write_text(repr(time.time() + 86400))
        with mock.patch("time.sleep") as nap:
            s2.S2(delay=1.1)._gate()
        self.assertLessEqual(nap.call_args[0][0], 61.1)
        s2.RATE_FILE.write_text("garbage")
        with mock.patch("time.sleep") as nap:
            s2.S2(delay=1.1)._gate()
        nap.assert_not_called()

    def test_paper_ref_forms(self):
        for given, want in (("2606.13705", "ARXIV:2606.13705"), ("arXiv:2606.13705v2", "ARXIV:2606.13705"),
                            ("https://arxiv.org/abs/2606.13705v1", "ARXIV:2606.13705"),
                            ("hep-th/9901001", "ARXIV:hep-th/9901001"),
                            ("arXiv:cs.CL/0501001v2", "ARXIV:cs.CL/0501001"),
                            ("10.18653/v1/x", "DOI:10.18653/v1/x"), ("DOI:10.1145/3-4(5)", "DOI:10.1145/3-4(5)"),
                            ("https://doi.org/10.1145/12.34", "DOI:10.1145/12.34"),
                            ("CorpusId:12", "CorpusId:12"), ("a" * 40, "a" * 40)):
            self.assertEqual(s2.paper_ref(given), want)

    def test_retry_wait_honours_the_server_then_backs_off(self):
        self.assertEqual(s2.retry_wait(0, "7"), 7)
        self.assertEqual([s2.retry_wait(n, None) for n in range(7)], [2, 4, 8, 16, 32, 60, 60])
        self.assertEqual(s2.retry_wait(0, "600"), 60)
        soon = email.utils.formatdate(time.time() + 30, usegmt=True)
        self.assertAlmostEqual(s2.retry_wait(0, soon), 30, delta=2)
        for odd in ("-5", "0", "nan", "Wed, 21 Oct 2015 07:28:00 GMT"):   # never below two seconds
            self.assertEqual(s2.retry_wait(0, odd), 2, odd)
        self.assertEqual(s2.retry_wait(2, "soon"), 8)

    def test_request_waits_as_asked_and_reports_the_status(self):
        def http(code, headers=None):
            return urllib.error.HTTPError("u", code, "x", headers or {}, io.BytesIO(b"no"))
        client = s2.S2(max_retries=3, delay=0)
        with mock.patch("urllib.request.urlopen", side_effect=http(429, {"Retry-After": "7"})), \
                mock.patch("time.sleep") as nap:
            with self.assertRaises(s2.S2Error) as stop:
                client.paper("x")
        self.assertIsNone(stop.exception.code)
        waits = [c.args[0] for c in nap.call_args_list]      # one before each retry
        self.assertEqual(len(waits), 2)
        for w in waits:
            self.assertAlmostEqual(w, 7, delta=0.5)
        self.assertGreater(float(s2.RATE_FILE.read_text()), time.time() + 6)   # the last 429 holds the gate
        with mock.patch("urllib.request.urlopen", side_effect=http(404)), mock.patch("time.sleep"):
            with self.assertRaises(s2.S2Error) as stop:
                client.paper("x")
        self.assertEqual(stop.exception.code, 404)
        client.key = "k" * 40
        with mock.patch("urllib.request.urlopen", side_effect=http(403)), mock.patch("time.sleep"):
            with self.assertRaises(s2.S2Error) as stop:
                client.paper("x")
        self.assertIn("rejected the API key", str(stop.exception))

    def test_lookup_is_none_only_for_a_missing_paper(self):
        client = s2.S2()
        with mock.patch.object(client, "paper", side_effect=s2.S2Error("HTTP 404", code=404)):
            self.assertIsNone(client.lookup("2601.22484"))
        with mock.patch.object(client, "paper", side_effect=s2.S2Error("exhausted")):
            with self.assertRaises(s2.S2Error):
                client.lookup("2601.22484")

    def test_check_fails_without_a_key(self):
        with mock.patch.object(s2, "load_api_key", return_value=None):
            code, _, err = run(s2._main, ["check"])
        self.assertEqual(code, 1)
        self.assertIn("no S2 API key", err)

    def test_key_problem(self):
        self.assertIsNone(s2.key_problem(None))
        self.assertIsNone(s2.key_problem("abcDEF123-_" * 3))
        self.assertIn("'%'", s2.key_problem("a" * 40 + "%"))
        self.assertIn("length 5", s2.key_problem("short"))

    def test_key_file_accepts_dotenv_assignment(self):
        key = "abcDEF123-_" * 4
        with tempfile.TemporaryDirectory() as d:
            kf = Path(d) / "api_key"
            with mock.patch.object(s2, "KEY_FILE", kf), mock.patch.dict("os.environ", {}, clear=True):
                for text in (f"{key}\n", f"S2_API_KEY={key}\n", f"export S2_API_KEY=\"{key}\"\n",
                             f"# Semantic Scholar\nS2_API_KEY='{key}'\n"):
                    kf.write_text(text)
                    self.assertEqual(s2.load_api_key(), key, text)


class TestRepos(unittest.TestCase):
    def test_slug(self):
        self.assertEqual(repos.slug("https://github.com/a-b/c.d/tree/main"), "a-b/c.d")
        self.assertEqual(repos.slug("owner/repo"), "owner/repo")
        self.assertEqual(repos.slug("https://github.com/owner/repo.git"), "owner/repo")
        self.assertIsNone(repos.slug("https://github.com/orgs/x"))

    def test_hf_row_and_link_detection(self):
        info = {"likes": 1536, "downloads": 1411161, "lastModified": "2024-01-02T00:00:00Z"}
        r = repos.hf_row("Qwen/Qwen3.5-35B-A3B", info, 365, "2026-10-18")
        self.assertIn("1,536 likes", r)
        self.assertIn("**stale**", r)
        self.assertEqual(repos._HF.search("https://huggingface.co/Qwen/Qwen3.5-35B-A3B/tree/main").group(1),
                         "Qwen/Qwen3.5-35B-A3B")
        self.assertIsNone(repos._HF.search("https://huggingface.co/datasets/nvidia/SPEED-Bench"))

    def test_row_flags_stale_archived_moved(self):
        info = {"full_name": "new/name", "stargazers_count": 1234, "pushed_at": "2024-01-01T00:00:00Z", "archived": True}
        r = repos.row("old/name", info, 365, "2026-10-18")
        self.assertIn("**archived**", r)
        self.assertIn("**stale**", r)
        self.assertIn("moved to new/name", r)
        self.assertIn("1,234", r)


if __name__ == "__main__":
    unittest.main()
