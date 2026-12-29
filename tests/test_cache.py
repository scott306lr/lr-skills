"""The answers of S2 and arXiv that the folders people have already hold. They are from
before S2 was asked for dates."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tests.support import undated

if TYPE_CHECKING:
    from tests.support import Folder

HYDRA = "Hydra: sequentially-dependent draft heads"
MEDUSA = "Medusa: Simple framework for accelerating LLM generation"
SEARCH = "acbcb4594caa16715b8f891a31151fd22ed12c4d.json"  # "x", 5 hits
LOOKUP = "8313db3219d6b5128a17628555175ed1dea2fff0.json"  # 2601.00001
REFERENCES = "5a75e09e5679fb2cba41988e209219e27ea93ede.json"  # of p1
CITATIONS = "2177c72e63abbde0b194c4c1a26c2ccd12283caf.json"  # of p1
HYDRA_ID = "46cd653a8b2efe34137f4694bba60baeec96d2a4.json"  # 2402.05109
MATCH = "2e53e16f2d02b93fb4ddf91fa4088276f6f9997f.json"  # title of Medusa
PAGE = f"""<html>
<li id="bib.bib1" class="ltx_bibitem"><span class="ltx_bibblock">Ankner.</span>
<span class="ltx_bibblock">{HYDRA}. arXiv:2402.05109</span></li>
<li id="bib.bib2" class="ltx_bibitem"><span class="ltx_bibblock">Cai.</span>
<span class="ltx_bibblock">{MEDUSA}.</span></li>
</html>"""


def test_a_survey_goes_on_from_the_answers_it_holds(folder: Folder) -> None:
    named = undated("p1", "A paper asked for by its id", arxiv="2601.00001")
    folder.cache(SEARCH, {"data": [undated("p2", "A paper found by a search")]})
    folder.cache(LOOKUP, named)
    _ = folder.run("seed", "--id", "2601.00001", "--query", "x", "--limit", 5)
    assert set(folder.papers()) == {"p1", "p2"}

    _ = folder.judge("p1 4")
    folder.cache(REFERENCES, {"data": []})
    folder.cache(CITATIONS, {"data": [{"citingPaper": undated("c1", "It cites p1")}]})
    page = folder.dir / ".cache" / "arxiv-html-2601.00001.html"
    _ = page.write_text(PAGE, encoding="utf-8")
    folder.cache(HYDRA_ID, undated("hy", HYDRA))
    folder.cache(MATCH, {"data": [undated("me", MEDUSA)]})
    _ = folder.run("trace")
    assert folder.edges() == [("c1", "p1"), ("p1", "hy"), ("p1", "me")]
    # But for the dates, which came later: once for what each command brought.
    assert len(folder.outside.asked) == 2
    assert all("?fields=publicationDate" in each for each in folder.outside.asked)
