"""What the tests share."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile

from evals.simulation import Paper


def paper(pid: str, about: str, cites: int = 5) -> Paper:
    return Paper(pid, f"{about} {pid}", f"A study of {about}, {pid}.", 2020, cites)


# Of the works 1 to 6.
_WITHOUT_DOI, _REJECTED = 3, 4


def work(n: int, words: int, cites: list[int], *, is_oa: bool = True) -> object:
    return {
        "id": f"https://openalex.org/W{n}",
        "title": f"Work {n}",
        "doi": None if n == _WITHOUT_DOI else f"https://doi.org/10.1000/W{n}",
        "publication_year": 2020,
        "cited_by_count": n,
        "referenced_works": [f"https://openalex.org/W{c}" for c in cites],
        "open_access": {"is_oa": is_oa},
        # "w1 w0 w1 w0 ...", by the places of each word
        "abstract_inverted_index_cleaned": {
            "w0": list(range(1, words, 2)),
            "w1": list(range(0, words, 2)),
        },
    }


WORKS = [
    work(1, 20, [2, 5, 99]),  # 99 is not in the review
    work(2, 20, [2]),  # as if it cited itself
    work(3, 20, []),
    work(4, 20, []),
    work(5, 20, [], is_oa=False),
    work(6, 19, []),  # too short an abstract
]


class Site:
    """Answers like dataverse.nl, and remembers what it was asked for."""

    def __init__(self, *more: str) -> None:
        self.asked: list[str] = []
        self.files: dict[str, bytes] = {}
        self.entries: list[object] = [{"dataFile": {"filename": "codebook.pdf"}}]
        for review in ("Clark_2021", "Moran_2020", *more):  # Moran is of the test split
            archive = io.BytesIO()
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("works_0.json", json.dumps(WORKS))
            topic = {"domain": "Social Sciences", "field": "Psychology"}
            about = {
                "title": f"What {review} found",
                "doi": f"https://doi.org/10.1000/{review}",
                "publication_year": 2021,
                "primary_topic": {
                    what: {"display_name": name} for what, name in topic.items()
                },
            }
            rows = "".join(
                f"https://openalex.org/w{n},{int(n != _REJECTED)}\r\n"
                for n in range(1, 7)
            )
            for name, content in {
                "labels.csv": f"openalex_id,label_included\r\n{rows}".encode(),
                "metadata_publication.json": json.dumps(about).encode(),
                "works_1.zip": archive.getvalue(),
            }.items():
                self.add(f"plus/{review}", name, content)

    def add(self, folder: str, name: str, content: bytes) -> None:
        number = str(len(self.entries))
        self.files[f"access/datafile/{number}"] = content
        sha1 = hashlib.sha1(content, usedforsecurity=False).hexdigest()
        file = {"id": number, "filename": name, "checksum": {"value": sha1}}
        self.entries.append({"directoryLabel": folder, "dataFile": file})

    def get(self, path: str) -> bytes:
        self.asked.append(path)
        listing = json.dumps({"data": {"files": self.entries}}).encode()
        return self.files.get(path, listing)
