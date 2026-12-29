"""The answers of S2 and arXiv that the folders people have already hold."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tests.support import record

if TYPE_CHECKING:
    from tests.support import Folder

HYDRA = "Hydra: sequentially-dependent draft heads"
MEDUSA = "Medusa: Simple framework for accelerating LLM generation"
SEARCH = "acbcb4594caa16715b8f891a31151fd22ed12c4d.json"  # "x", 5 hits
LOOKUP = "8313db3219d6b5128a17628555175ed1dea2fff0.json"  # 2601.00001
REFERENCES = "5a75e09e5679fb2cba41988e209219e27ea93ede.json"  # of p1
CITATIONS = "2177c72e63abbde0b194c4c1a26c2ccd12283caf.json"  # of p1
BATCH = "1d2216f82d8053ab1f8663cc1b4ea22234ea7a67.json"  # arXiv id of Hydra
MATCH = "2e53e16f2d02b93fb4ddf91fa4088276f6f9997f.json"  # title of Medusa
PAGE = f"""<html>
<li id="bib.bib1" class="ltx_bibitem"><span class="ltx_bibblock">Ankner.</span>
<span class="ltx_bibblock">{HYDRA}. arXiv:2402.05109</span></li>
<li id="bib.bib2" class="ltx_bibitem"><span class="ltx_bibblock">Cai.</span>
<span class="ltx_bibblock">{MEDUSA}.</span></li>
</html>"""


def test_a_survey_goes_on_from_the_answers_it_holds(folder: Folder) -> None:
    named = record("p1", "A paper asked for by its id", arxiv="2601.00001")
    folder.cache(SEARCH, {"data": [record("p2", "A paper found by a search")]})
    folder.cache(LOOKUP, named)
    _ = folder.run("seed", "--id", "2601.00001", "--query", "x", "--limit", 5)
    assert set(folder.papers()) == {"p1", "p2"}

    _ = folder.store("set", "p1", "--decision", "keep")
    folder.cache(REFERENCES, {"data": []})
    folder.cache(CITATIONS, {"data": [{"citingPaper": record("c1", "It cites p1")}]})
    page = folder.dir / ".cache" / "arxiv-html-2601.00001.html"
    _ = page.write_text(PAGE, encoding="utf-8")
    folder.cache(BATCH, [record("hy", HYDRA)])
    folder.cache(MATCH, {"data": [record("me", MEDUSA)]})
    _ = folder.run("trace")
    assert folder.edges() == [("c1", "p1"), ("p1", "hy"), ("p1", "me")]
    assert folder.outside.asked == []
