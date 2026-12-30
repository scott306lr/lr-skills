# How good is a survey, by the decisions of experts?

For who is about to change the skill: what to run, what counts as better, what was found,
and what was tried without success. The answers are those of systematic reviews that
experts screened. Nothing here is part of the skill.

## What to run, and when

| when you change | run | better is |
| --- | --- | --- |
| the order of `show DIR frontier`, or when reading stops | `quick` while you work, then `full`, before and after | [less read for the same papers](#the-order), and [no more missed](#when-to-stop-reading) |
| the wording of the grades | `sheet`, a fresh Claude session, `grades` | [a wider gap](#the-grades) between included and rejected |
| the search, or the skill as a whole | the skill on a question of `frames.json`, then `recall` | [more of what the experts included](#whole-surveys), in a survey that is no larger |

```sh
uv run python -m evals quick                 # 15 small reviews, a minute
uv run python -m evals full                  # all 91 reviews, 17 minutes
uv run python -m evals compare OLD.json NEW.json

uv run python -m evals sheet REVIEW          # papers for Claude to grade
uv run python -m evals grades                # the grades against the experts
uv run python -m evals recall REVIEW DIR     # a finished survey against the experts
```

The first run downloads the data (1.2 GB, 5 to 10 minutes) and keeps 300 MB of it in
`~/.cache/paper-survey-evals`. `quick` and `full` save their results there and print the
path. They use up to 16 cores. With `--records all` they also take the papers without an
abstract, but `full` was too slow with it to finish.

To compare two versions, run each in its own checkout. For a version with other commands,
take the `evals/` of its time or adapt `program.py`, as the branch `evals-75f7108` does.
`compare` still reads the results, and refuses them when the papers or the simulation differ.

**The test split is spent and must not be run again**, so no command does. It was used twice:
for the numbers of a first version, and for the choice of the text model. Who chooses between
orders again needs new data, as every choice made on the train split flatters what it picks.

## The order

**Today:** by the words of the graded papers (a linear SVM on their titles and abstracts) and
their links to papers in the survey.

A run knows three included papers and three others, drawn at random. It reads the first
1% of the list, tells the program the experts' answers (included: grade 4, else 2), and
asks for the list again. The citations of a paper become known once it is included. A review
counts with the mean over its starts, 3 in `quick` and 5 in `full`. In percent of the papers
to read:

- **read to 95%**: read until 95% of the included papers are found. WSS@95 is 95 less this.
  With few included papers it hangs on the last one.
- **ATD**, average time to discovery: read until an included paper is found, on average
  over these ([Ferdinands et al. 2023](https://doi.org/10.1186/s13643-023-02257-7)). It is
  steadier.
- **recall@10, recall@20**: found after reading 10% or 20%.

Go by the change in each review, which `compare` gives with its 95% interval (bootstrap over
reviews), and call it clear when the interval leaves out 0. An order is better when *read to
95%* or ATD clearly is, and neither is clearly worse.

Medians over the reviews. ASReview is a widely used screening tool, here with its default
model of version 3.3, an SVM on titles and abstracts:

| order | train, 91 reviews: read to 95% | ATD | test, 23 reviews: read to 95% | ATD |
| --- | ---: | ---: | ---: | ---: |
| the program | 22.0 [19.1, 27.6] | 7.8 [5.9, 9.6] | 24.2 [12.3, 35.9] | 7.6 [4.3, 10.8] |
| ASReview | 22.1 [18.1, 26.9] | 7.8 [6.3, 9.4] | 20.6 [18.3, 32.0] | 8.5 [3.9, 11.1] |
| by links alone | 76.4 [64.6, 83.1] | 26.4 [22.4, 30.7] | | |
| by citation count | 81.6 [76.9, 85.0] | 40.4 [38.6, 43.9] | | |
| by chance | 93.2 [91.6, 93.7] | 49.7 [49.1, 50.4] | | |

- The program reads about as much as ASReview: 0.2 [-0.7, 1.3] more to 95% on the train
  split, and 1.2 [-2.1, 2.2] more on the test split, with less in 9 reviews and more in 14.
- Where many papers have no abstract, links help. On all records of the 15 quick reviews the
  program reads 39.5 [33.7, 50.8] to 95% and ASReview 57.5. It reads less in 10 of the 15, by
  6.8 [-1.4, 18.7], and its ATD is less in 13, by 2.4 [0.4, 5.7].
- It does worse where fewer of the included papers are linked to another one. Where half or
  more are, in 53 reviews, it reads 19.4 [16.0, 22.6] to 95%, with an ATD of 5.8. Where less
  than half are, in 28, it is 31.1 [21.1, 46.0] and 10.8, and where none is, in 10, 30.8 [7.8,
  62.6] and 15.2.

How far to trust this:

- About 24 orders were tried on the train split, and ASReview was tuned on it, so there both
  look better than they are. The test split had a say in the text model alone.
- The program on the test split is the trial of that model, with the SVM of scikit-learn. The
  one in plain Python was not run there. On the train split the two differ by at most 0.4 in
  any review.
- The other orders are not in the repo any more. Their code is at `2cf5fbf`.

Tried and rejected:

- **Links alone.** They find the first papers well, but a paper without a link waits at the
  end. With words, 86 of the 91 reviews read less and 5 more, by 41.4 [34.9, 47.4].
- **Words alone.** On all records of the quick reviews they read 5.9 [0.8, 6.9] more than
  words with links (measured with naive Bayes).
- **Naive Bayes instead of the SVM.** The SVM is a little better in both measures: on the test
  split by 0.8 [-1.1, 3.1] and 0.3 [-0.1, 0.7], and with all records, on its 17 reviews of at
  most 5000 of them, by 1.7 [-0.2, 4.0] and 0.2 [-0.6, 0.8]. None of these is clear, and on the
  train split only ATD is, by 0.1 [0.0, 0.3], but that met the rule written down before.
  Recall@10 gained nothing. The price is time: 1.3 to 2.0 s for a list of 5200 papers, not 0.9
  to 1.1.
- **Word pairs besides words**, as ASReview has them: no clear gain, -0.3 [-0.7, 0.0] in
  reading to 95% and 0.0 [-0.1, 0.1] in ATD, for three times the time.
- **Another place for papers without an abstract.** They come late as their text is missing:
  with half of the abstracts taken away, the same papers come later in 37 of 43 reviews. To
  rank by title alone, or by the better of title and text, changed nothing. To rank them among
  their own kind brings them up by 1.0 [0.4, 1.6] points and puts the others down by 0.5 [0.2,
  1.1]. The first 200 titles then hold more in 21 reviews and less in 11, no more than by
  chance (p = 0.11). Abstracts from elsewhere would do more. The trial is not in the repo.

## When to stop reading

**Today:** `set-aside` leaves the rest unread after enough papers in a row that do not belong.
How many are enough is the test of
[Callaghan and Müller-Hansen 2020](https://doi.org/10.1186/s13643-020-01521-4), for 80% of the
papers, and at least 50. `quick` and `full` hold it against fixed numbers. Better is to read
less while the worst reviews find as much. On the train split:

| stop after | read | found | a tenth find less than | the worst finds |
| --- | ---: | ---: | ---: | ---: |
| 50 in a row | 20.5 [17.8, 26.6] | 93.8 [90.6, 96.2] | 65.7 | 5.0 |
| 100 in a row | 33.9 [28.8, 42.2] | 100.0 [97.0, 100.0] | 80.6 | 40.0 |
| 200 in a row | 55.9 [43.9, 75.2] | 100.0 [100.0, 100.0] | 92.6 | 57.5 |
| the program's rule | 62.1 [57.6, 66.3] | 100.0 [100.0, 100.0] | 96.2 | 86.7 |

- Of the 455 single runs one finds less than 80%. The price is reading: a tenth of the reviews
  read 91.5% of the list or more.
- 19 rules were tried on these reviews, so the one chosen may look better than it is.
- Each round of tracing brings a survey a new list, and each may end early. This has one list.

Which papers end the row was measured on five surveys that Claude made and graded, 22,542
titles, read again to where each rule stops. A paper of grade 4 and up does, or a 3 too where
that is sooner. That reads 9,588 titles and misses 4 of the 517 papers of grade 4 and up and
114 of the 1825 3s. The replay is not in the repo, as the surveys are not.

Tried and rejected:

- **A fixed number in a row**: safe in one review, it misses much in another.
- **The test for 95%**: it reads 95.2% of the list, so it saves nothing.
- **To look back past a paper that belongs**, as its authors do: 63.0% read in the mean and not
  63.2, and the same found.
- **To end the row at a paper found out of turn**, as by a title: 64.7% read and not 64.1, and
  the same found.
- **To end it at every 3**: 11,865 titles read, for 1 and 41 missed and not 4 and 114.
- **To end it only at a 4**: in small surveys it reads 19% to 51% more than with every 3.

## When to stop searching

**Today:** the search is done when nothing is left to trace, and new searches found enough of
the papers of grade 4 and up again and no new one. How many are enough is the same test: 13 of
96, and 5 of 5.

The searches of two surveys were made again, 2000 times in another order each. The table has
the share of the papers of grade 4 and up that any search finds and that was held at the end,
in the survey on code smells. The last column has as many searches mixed in that are off topic:

| ends after | held: median, a tenth less than | with searches off topic |
| --- | ---: | ---: |
| 1 search without a new one (rejected) | 30, 8 | 8, 2 |
| 100 papers without a new one (rejected) | 80, 58 | 22, 4 |
| enough found again (the program) | 89, 72 | 89, 72 |

- In the other survey, on testing, the program's rule never ended the search. That was right:
  the survey kept only 15 of the 48 papers that the experts included.
- No rule that looks at the searches can tell of papers that no such words lead to.
- Two surveys, graded by Claude, show how the rules differ and not how much a survey misses.
  The replay is not in the repo, as the kept answers of Semantic Scholar are not.

## The wide search

**Today:** besides queries, of which each returns the best 40 papers, `seed` takes the 1000 most
cited and the 1000 newest papers that have a key term of the question in the title or abstract.
Where the question joins two things, it asks for both only if that brings more of the papers
that the queries found.

Eight train reviews were searched for, with terms and 12 queries that a model wrote from the
title and abstract of each. The papers were read in the order of the program to where its rule
stops, then again after one round of `trace`. The reviews and the way to count were fixed
before. Medians:

| | included read | of the 10 most cited | of the newest fifth | titles read |
| --- | ---: | ---: | ---: | ---: |
| queries and trace | 59.5% | 8.5 | 65.5% | 870 |
| queries, wide search and trace | 73.5% | 10 | 80.5% | 1725 |

- **The newest 1000 rest on reasoning, not on these numbers.** The 2000 most cited did as well,
  but by the citation counts of 2026, which who asks for last month's papers does not have. In
  one trial the wide search brought a finished survey 44 papers of the last two months that it
  had never seen, of which about 8 are on its question.
- **Terms that are too wide bring nothing.** Those of one review had a word of another field:
  97,505 papers matched, and none of the 2000 taken was included. The table has that review
  with its terms mended after the fact. Without that the newest fifth could be 70%, and the
  titles read 1850. So `seed` says how many papers show each term.
- 8 reviews, with terms by one model. A paper that no expert judged counts as wrong, so the
  titles read are an upper bound. The trial is not in the repo.

Tried and rejected:

- **A second round of `trace` instead**: 68.5%, for 1095 titles.
- **All papers with the terms, not 2000**: 82%, for 2425 titles.
- **Always both things, or always the first alone.** In the six reviews that join two things
  both are better: 55% are read before any trace, and 25% with the first alone. In two
  questions of real surveys both are worse: 20 of 42 are read and not 36, and 13 of 48 and not
  20. What the queries found told the two kinds apart in all eight, though these two questions
  gave the idea.

## The grades

**Today:** the list in `SKILL.md`: a 2 when in doubt, and a 4 also for an idea that opens a new
direction. `sheet REVIEW` draws up to 70 included and 70 rejected papers with an abstract, mixes
them, and writes them with those rules. Tell a fresh Claude session, one for each grader, with
the paths that the command prints and `a`, `b`... for GRADER:

> Read SHEET and do what it says. Write the answer to GRADES. Open no other file.

`grades` scores all that is there. AUC is how often an included paper has the higher grade of
the two, against a rejected one. From 3 up a paper is in the survey:

| review | included | rejected | AUC | included at 3+ | rejected at 3+ | included at 4+ | rejected at 4+ |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Greca_2023 | 24 | 70 | 0.907 | 100% | 31% | 67% | 11% |
| Clarinval_2021 | 19 | 70 | 0.987 | 95% | 3% | 79% | 0% |
| van_Heugten_Breurkes_2022 | 13 | 70 | 0.955 | 100% | 16% | 62% | 3% |

- 3 reviews, all on computing, with 56 included papers and one grader each. Two graders of one
  sheet once differed by 7 points in what they rejected, so a few points say nothing.
- **That the 4 for new directions finds them is not shown.** On 31 recent papers on another
  topic, 6 of the 16 with an idea of another kind got a 4 or more, with that rule and without.
- Included papers are far more common on a sheet than in a search, so the share at 3+ is not
  that of a survey. Claude may know the reviews from its training.
- The rules lost half a sentence since, on when reading ends, and were not measured again.

Tried and rejected: **a 3 when in doubt**. It lost none of the 56, where a 2 lost 3 at first
and 1 now, but let 33%, 7% and 26% of the rejected in.

## Whole surveys

`frames.json` has a question, a scope and a criterion for two reviews on computer science,
under `surveys`, from their titles and abstracts alone. Run the skill on one in a fresh
session, to the end. Say at the start that the map stays on your computer, and at the
check-ins only to go on. `recall REVIEW DIR` then says how many of the papers that the experts
included are at each grade, set aside unread, outside the years or never seen, and names the
missed ones.

Each was made four times as the skill changed, by a fresh session each time. The first and the
last, where *core* is the 10 included papers that the most others cite:

| review | skill at | found | core found | core kept | at 3+ | at 4+ | kept, of all papers |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Zakeri-Nasrabadi_2023a, datasets of code smells, 42 included | `15cae23` | 38 | 10 | 9 | 31 | 23 | 475 of 5228 |
| | `394f471` | 41 | 10 | 9 | 33 | 22 | 464 of 5551 |
| van_Heugten_Breurkes_2022, unit and acceptance testing, 48 included | `15cae23`, then `db5d4b0` | 28 | 7 | 6 | 22 | 13 | 849 of 5172 |
| | `394f471` | 34 | 10 | 6 | 21 | 10 | 616 of 8068 |

- **On testing the last survey found more and kept no more.** Of what it read and left out, much
  is on the generation of tests, on mutation testing and on safety. Its check-in had proposed to
  leave out the first, and got its "go on". It ended by saying that it was not done.
- **One run each.** The two in between kept 32 and 32 of the 42, and 15 and 21 of the 48. So a
  difference of a few papers says nothing, and none of this shows which change did what. The two
  reviews also suggested some of the changes.
- The sessions on testing had one line for a question, not the frame.
- A paper that is not on the list of the experts is not wrong. They had strict criteria, a date
  limit and a search of their own.
- *Never seen* includes papers that Semantic Scholar does not hold, and records with another DOI
  and another title. Look the missed ones up.

### A field that moves fast

No experts' list says what the state of the art was last month. So a session made a survey at
`07d223c` on a field that played no part in the work: how close diffusion language models are to
autoregressive ones. Another session, which had not seen it, wrote its own list from the web
first (10 core papers, 8 results or systems, 8 new directions), and only then opened the survey
and checked 15 claims in their sources.

- **Found:** every paper of that list, two of them graded 2.
- **True:** no invented paper or link, and no headline number copied wrong. One general sentence
  was false. Six more claims had right numbers and misled, three of them by leaving out an
  objection that the survey's own notes held.
- **Missing in the text:** which diffusion model leads, and two busy lines of new work whose
  papers were in the survey.

Step 6 of the skill then got rules for the two sections, and a stranger who checks them. Written
again by the rules alone, the two sections still had 25 faults by that check, so the rules do
not replace it. No whole survey has been made with that step yet.

**Surveys and checkers are both Claude**, so what both overlook does not show.

## The data, and what it cannot show

[SYNERGY+](https://github.com/asreview/synergy-dataset) 4.0 (CC0,
[DataverseNL](https://doi.org/10.34894/DDCVCV)): systematic reviews with the experts' decision on
every record, the citations between them from OpenAlex, and an official split. Decisions made by
Claude in the order under test would favor that order; these cannot. The benchmark is the
open-access records that have an abstract, in the 91 train reviews 135,968, of which 3,802 are
included.

- Mostly medicine and psychology. Computer science has 9 train reviews and 6 test reviews.
- That cut leaves 36% of what the experts screened, and takes links away: in the median review
  57% of the included papers are linked to another one, against 75% among all records.
- All papers are on the list from the start, and every citation of an included paper becomes
  known. In a survey search and tracing bring papers in over time, and `trace` passes some over.
  So this measures the order, not what tracing finds.
- The data has no question of a review, so the program gets none. In a survey it helps the order
  before the first grades.
- Experts decided on full texts, by strict criteria, with yes or no. A survey takes a paper for
  being useful, and grades it by title and abstract.
- Citation counts are those of 2026, not of when the review was made.
