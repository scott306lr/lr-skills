# How good is the order of `show DIR frontier`?

This screens systematic reviews again, in the order in which the program lists the
papers, and counts how much has to be read until the papers that the experts included
are found. It is for developers and is not part of the skill.

## Run it

```sh
uv run python -m evals quick                 # 15 small train reviews, half a minute
uv run python -m evals full                  # the 91 train reviews, 16 to 18 minutes
uv run python -m evals full --order program  # without the other orders
uv run python -m evals compare OLD.json NEW.json
uv run python -m evals folder DIR            # your own survey, which is only read
```

The first run downloads the data (1.2 GB for the train split, 5 to 10 minutes) and
keeps 300 MB of it in `~/.cache/paper-survey-evals`. Each run saves its results there and
prints the path. Reviews run side by side, on at most 16 cores.

To compare two versions, run each in its own checkout and give both files to `compare`. It
refuses them when the papers, the labels or the simulation differ. A version with other
commands needs its own `evals/program.py`: branch `evals-75f7108` of the gate has the one
for `75f7108`, with the rest of this folder as it is here.

`full --split test` is for final numbers. **Do not choose a design by it.** It has never
been run, and its reviews have not been downloaded.

## What is measured

A run knows three included papers and three others, drawn at random. It reads the first
1% of the list, tells the program the experts' answers (included: grade 4, else 2), and
asks for the list again. The citations of a paper become known once it is included, as
when `trace` follows it (but see the limits). All orders get the same starts, and equal
papers go by lot. A review counts with the mean over its starts. Known papers are left
out of all numbers, which are in percent of the papers to read:

- **read to 95%**: read until 95% of the included papers are found. WSS@95 is 95 less
  this ([Cohen et al. 2006](https://doi.org/10.1197/jamia.M1929)).
- **recall@10, recall@20**: found after reading 10% or 20%.
- **ATD**, average time to discovery: read until an included paper is found, on average
  over these ([Ferdinands et al. 2023](https://doi.org/10.1186/s13643-023-02257-7)).

With few included papers, 95% of them is all of them, so *read to 95%* hangs on the
last one. ATD is steadier.

The other orders are chance, the citation count, and two models of ASReview, a widely
used screening tool: its default in version 3.3 (ELAS u5, a linear SVM on TF-IDF) and the
one that stands in for version 1 (ELAS u3, naive Bayes). `test_orders.py` holds both to
the scores that ASReview itself gives. They read titles and abstracts, which the program
does not. ELAS u5 was tuned on this train split, so it looks better here than it is.

## The data

[SYNERGY+](https://github.com/asreview/synergy-dataset) 4.0 (CC0, [DataverseNL](https://doi.org/10.34894/DDCVCV)):
systematic reviews with the experts' decision on every record, the citations between
them from OpenAlex, and an official train/test split. Decisions made by Claude in the
order under test would favor that order; these cannot.

The benchmark is the open-access records that have an abstract: 168,948 in 114 reviews.
The train split has 135,968 of them in 91 reviews. Of these 3,802 are included, 2.6% in
the median review. 43 reviews are on health, 24 on social, 15 on physical (9 of them
computer science) and 9 on life sciences.

This cut takes links away. It leaves 36% of what the experts screened, and in the median
review 57% of the included papers are linked to another included one, against 75% among
all records. `--records all` measures on all records; those that are cut have no abstract.

## Results

The program at `95ee261` on the train split, 5 starts, in the median review, with the 95%
interval of that median (bootstrap over reviews). The test split has not been run. The
tool also prints the middle half of the reviews, and all pairs.

| order | read to 95% | WSS@95 | recall@10 | recall@20 | ATD |
| --- | ---: | ---: | ---: | ---: | ---: |
| program | 76.4 [64.6, 83.1] | 18.6 [11.9, 30.4] | 41.9 [33.2, 52.3] | 60.0 [47.6, 66.2] | 26.4 [22.4, 30.7] |
| random | 93.2 [91.6, 93.7] | 1.8 [1.3, 3.4] | 9.8 [9.1, 10.5] | 20.7 [20.0, 21.2] | 49.7 [49.1, 50.4] |
| citation count | 81.6 [76.9, 85.0] | 13.4 [10.0, 18.1] | 10.8 [9.4, 15.0] | 25.9 [22.2, 30.0] | 40.4 [38.6, 43.9] |
| ASReview SVM | 22.1 [18.1, 26.9] | 72.9 [68.1, 76.9] | 71.9 [66.7, 81.5] | 93.1 [90.5, 96.2] | 7.8 [6.3, 9.4] |
| ASReview NB | 24.5 [21.0, 28.8] | 70.5 [66.2, 74.0] | 73.3 [66.2, 77.6] | 90.5 [86.2, 93.5] | 7.9 [7.3, 10.4] |

By how many of the included papers cite, or are cited by, another one, and by subject.
Read to 95%:

| reviews | n | program | random | citation count | ASReview SVM | ASReview NB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| all reviews | 91 | 76.4 [64.6, 83.1] | 93.2 [91.6, 93.7] | 81.6 [76.9, 85.0] | 22.1 [18.1, 26.9] | 24.5 [21.0, 28.8] |
| no included paper linked to another | 10 | 73.5 [51.1, 84.5] | 80.8 [64.0, 87.7] | 75.9 [66.7, 88.3] | 28.4 [9.6, 76.9] | 29.7 [6.7, 74.5] |
| less than half of them linked | 28 | 91.2 [82.3, 94.1] | 93.7 [92.0, 95.1] | 81.7 [77.9, 89.1] | 28.0 [20.1, 41.5] | 34.9 [24.8, 50.0] |
| half or more linked | 53 | 64.6 [51.7, 76.1] | 93.5 [90.4, 94.0] | 82.0 [74.9, 86.7] | 18.1 [14.5, 23.2] | 22.3 [16.7, 26.0] |
| Health Sciences | 43 | 76.4 [63.8, 83.8] | 93.5 [92.3, 94.2] | 80.7 [74.9, 88.2] | 20.5 [17.2, 25.8] | 23.4 [19.3, 28.8] |
| Social Sciences | 24 | 80.3 [64.6, 91.6] | 93.3 [88.1, 94.5] | 83.3 [70.5, 90.8] | 36.2 [21.7, 41.8] | 35.6 [25.1, 49.9] |
| Physical Sciences | 15 | 61.6 [41.1, 88.7] | 87.9 [86.1, 94.9] | 78.9 [71.7, 84.2] | 12.2 [9.6, 26.9] | 16.7 [9.0, 27.1] |
| Life Sciences | 9 | 60.1 [40.6, 87.6] | 93.5 [84.1, 95.1] | 82.0 [68.8, 86.9] | 17.2 [5.4, 72.3] | 24.3 [5.0, 72.6] |
| field Computer Science | 9 | 84.4 [41.1, 96.4] | 87.4 [83.3, 94.9] | 80.8 [71.7, 96.0] | 22.1 [9.6, 38.0] | 26.8 [6.7, 45.3] |

ATD:

| reviews | n | program | random | citation count | ASReview SVM | ASReview NB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| all reviews | 91 | 26.4 [22.4, 30.7] | 49.7 [49.1, 50.4] | 40.4 [38.6, 43.9] | 7.8 [6.3, 9.4] | 7.9 [7.3, 10.4] |
| no included paper linked to another | 10 | 44.4 [32.3, 50.3] | 49.5 [45.0, 57.4] | 52.3 [44.8, 58.9] | 12.7 [6.5, 32.5] | 16.3 [4.6, 34.7] |
| less than half of them linked | 28 | 38.9 [34.9, 45.2] | 49.6 [48.0, 51.8] | 37.6 [32.1, 46.3] | 11.6 [7.7, 14.3] | 12.0 [8.8, 15.3] |
| half or more linked | 53 | 18.1 [14.8, 20.5] | 49.7 [49.3, 50.4] | 39.3 [38.3, 42.8] | 6.3 [5.0, 7.8] | 7.3 [5.7, 9.3] |
| Health Sciences | 43 | 23.3 [19.8, 28.4] | 49.6 [48.8, 50.3] | 39.2 [34.3, 42.8] | 7.2 [6.0, 8.5] | 7.6 [6.9, 10.1] |
| Social Sciences | 24 | 34.5 [27.2, 40.1] | 49.4 [48.3, 52.3] | 44.2 [36.5, 53.3] | 11.4 [7.8, 14.5] | 13.3 [8.5, 15.5] |
| Physical Sciences | 15 | 18.7 [11.8, 42.7] | 50.4 [48.8, 56.9] | 40.7 [37.7, 44.8] | 5.6 [3.9, 9.4] | 6.0 [4.3, 10.8] |
| Life Sciences | 9 | 24.9 [17.3, 42.0] | 49.5 [46.6, 51.4] | 42.8 [27.2, 48.5] | 7.8 [3.3, 27.9] | 7.8 [3.7, 29.2] |
| field Computer Science | 9 | 29.4 [9.5, 49.2] | 53.9 [48.8, 59.0] | 40.7 [32.2, 45.2] | 6.7 [3.9, 13.3] | 7.6 [5.9, 16.9] |

What this says:

- Links find the first papers well and the last ones badly. The program beats the
  citation count by far at 10% and 20%, and by 7.7 [0.5, 14.0] points in read to 95%,
  where it is worse in 35 of 91 reviews. A paper without a link to the survey waits at
  the end of the list, where only its year counts.
- Words find more than links here: ASReview reads 43.2 [34.4, 47.5] points less than the
  program, and is better in 82 of 91 reviews.
- Links do better where there are more of them. On *all* records of the 15 quick reviews
  the program has an ATD of 18.2 against 25.3 on the open ones, and ASReview's SVM 16.8
  against 13.5, as most records there have no abstract for it.

`75f7108` ordered papers without links by their citation count, and `95ee261` orders them
by year. In all reviews together that made no clear difference. The last column has the
median change, and in how many reviews it was for the better and for the worse:

| measure | n | 75f7108 | 95ee261 | change |
| --- | ---: | ---: | ---: | ---: |
| read to 95% | 91 | 76.6 [72.1, 81.8] | 76.4 [64.6, 83.1] | -0.2 [-6.6, 1.3] 48:42 |
| recall@10 | 91 | 42.0 [35.8, 48.5] | 41.9 [33.2, 52.3] | 0.0 [0.0, 0.0] 34:32 |
| recall@20 | 91 | 58.5 [53.3, 65.3] | 60.0 [47.6, 66.2] | 0.0 [0.0, 2.4] 41:31 |
| ATD | 91 | 26.2 [23.7, 29.1] | 26.4 [22.4, 30.7] | -0.3 [-1.2, 1.4] 49:41 |

Where less than half of the included papers are linked it was for the worse: ATD changed
by 4.3 [1.6, 9.7], 7 for the better and 21 for the worse. Where half or more are linked it
changed by -0.5 [-2.3, -0.1], 35 for the better and 17 for the worse.

## Limits

- The papers come from a keyword search and are all on the list from the start. In a
  survey, search and tracing bring them in over time, and those that tracing brings have
  a link. So this measures the order, not what tracing finds, and has more papers without
  links than a survey does.
- All citations of an included paper become known. `trace` passes over papers that very
  many others cite, and enters only so many per paper and direction, unless told otherwise.
- Mostly medicine and psychology. Computer science has 9 reviews.
- Experts decided on full texts, by strict criteria. A survey takes a paper for being
  useful, and has grades where this has yes and no.
- Citation counts are those of 2026, not of when the review was made.
- Of your own survey only the papers that someone judged are used. You judged them in
  the order of the program, which favors it.
