# How good is a survey, by the decisions of experts?

Three things are held against systematic reviews that experts screened:

- **the order** of `show DIR frontier`: how much has to be read until the papers that the
  experts included are found, and what is missed by who stops when the program allows it;
- **[the grades](#the-grades)** that Claude gives;
- **[whole surveys](#whole-surveys)**: how much of what the experts included they have.

This is for developers and is not part of the skill.

## Run it

```sh
uv run python -m evals quick                 # 15 small train reviews, a minute
uv run python -m evals full                  # the 91 train reviews
uv run python -m evals full --order program  # without the other orders, 17 minutes
uv run python -m evals compare OLD.json NEW.json
uv run python -m evals folder DIR            # your own survey, which is only read

uv run python -m evals sheet REVIEW          # papers for Claude to grade
uv run python -m evals grades                # the grades against the experts
uv run python -m evals recall REVIEW DIR     # a finished survey against the experts
```

The first run downloads the data (1.2 GB for the train split, 5 to 10 minutes) and
keeps 300 MB of it in `~/.cache/paper-survey-evals`. Each run saves its results there and
prints the path. Reviews run side by side, on at most 16 cores.

To compare two versions, run each in its own checkout and give both files to `compare`. It
refuses them when the papers, the labels or the simulation differ. For a version with
other commands, take this folder as it was at `be9af5f`, and change its `program.py` to
drive that version and to have its `STOP_RULE`. The branch `evals-75f7108` has this for
`75f7108`, with the folder as it was at `cfe4602`. Its results still compare with those
made here.

**Do not run `full --split test` again.** It was used twice: at `be9af5f` for the final
numbers of that version, and once more for [the choice of the text
model](#the-choice-of-the-text-model). It is spent, and a later choice needs new data.

## How the order is measured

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
the scores that ASReview itself gives. They read titles and abstracts, as
the program does, but no citations. ELAS u5 was tuned on this train split, and the program
has its settings and an order chosen there from about 24, so both look better on it than
they are.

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

## The order: final numbers

The test split, 23 reviews (33,001 papers, 597 included). No setting was chosen on it,
but it had a say in whether the program takes the SVM or stays with naive Bayes, so it may
favor the program a little. Median over the reviews with its 95% interval (bootstrap over
reviews), 5 starts:

| order | read to 95% | recall@10 | recall@20 | ATD |
| --- | ---: | ---: | ---: | ---: |
| program at `75f7108`, before this work | 81.8 [71.6, 86.7] | 34.7 [26.7, 44.2] | 46.7 [40.0, 59.4] | 29.7 [23.1, 32.3] |
| program at `be9af5f`, with naive Bayes | 22.9 [12.0, 40.7] | 77.1 [65.0, 90.9] | 89.5 [82.7, 100.0] | 8.0 [5.1, 10.4] |
| program with the SVM | 24.2 [12.3, 35.9] | 77.1 [58.3, 91.4] | 92.4 [81.7, 100.0] | 7.6 [4.3, 10.8] |
| ASReview SVM | 20.6 [18.3, 32.0] | 66.7 [53.1, 91.4] | 93.3 [83.6, 97.1] | 8.5 [3.9, 11.1] |
| ASReview NB | 29.3 [16.0, 37.7] | 62.8 [56.7, 83.9] | 83.6 [80.0, 96.7] | 10.8 [5.8, 12.1] |

- Since `75f7108` reading to 95% fell by 45.1 [29.1, 55.5], and in each of the 23 reviews.
  In the 6 on computer science it fell from 85.1 to 14.8.
- The program reads about as much as ASReview: 1.2 [-2.1, 2.2] more than its SVM, with
  less in 9 reviews and more in 14, and 1.6 [0.6, 3.9] less than its naive Bayes.
- Who stops by the rule of the program reads 64.1 [54.3, 66.5] and finds all in the median
  review, and 91.7 in the worst.

The line with the SVM comes from the trial, which had the SVM of scikit-learn in the
program. The program at `57bb73a` has one in plain Python, and was not run on the test split.
On the train split it gives the order of the trial: 377 of the 455 runs find every included
paper at the same place, and in no review does *read to 95%* or ATD differ by more than 0.4.

## The choice of the text model

The program learns from the titles and abstracts of the graded papers. It did so with naive
Bayes before `57bb73a`, and does now with a linear SVM that has the settings of ELAS u5, but
counts single words and no pairs. The rule for the choice was written down before the runs.
It goes by the median of the change in each review, in *read to 95%* and in ATD. On the
test split neither could be worse, with the open records or with all of them, and one had to
be better. On the train split one had to be clearly better and none clearly worse.

The change from naive Bayes to the SVM, where less is better, and in how many reviews it was
for the better and for the worse. The runs with all records took too long, so before any of
them had a result they were cut to the reviews of at most 5000 records, with 2 starts:

| reviews | n | read to 95% | ATD |
| --- | ---: | ---: | ---: |
| train, open records | 91 | -0.6 [-1.0, 0.0] 52:37 | -0.1 [-0.3, -0.0] 56:34 |
| train, all records | 70 | -0.0 [-0.6, 0.7] 35:35 | -0.1 [-0.2, 0.1] 40:30 |
| test, open records | 23 | -0.8 [-3.1, 1.1] 14:9 | -0.3 [-0.7, 0.1] 13:10 |
| test, all records | 17 | -1.7 [-4.0, 0.2] 11:6 | -0.2 [-0.8, 0.6] 10:7 |

- So the rule was met. The median of the open test reviews themselves went the other way in
  *read to 95%*, from 22.9 to 24.2, as it is another review that lies in the middle now.
- The gain is small. It goes the same way in nearly every set, but is clear only in ATD on
  the open records of the train split, on which ELAS u5 was tuned, and in neither test set.
- Early on nothing is gained: recall@10 on the open records of the test split got better in
  4 reviews and worse in 10, with a median of 0.0 [-2.2, 0.0].
- Word pairs, which ELAS u5 has too, were not clearly better than single words: -0.3
  [-0.7, 0.0] in reading to 95% and 0.0 [-0.1, 0.1] in ATD on the open records of the train
  split. They take three times as long.
- The price is time. `show DIR frontier` takes 1.3 to 2.0 s for 5200 papers on Python 3.10,
  where it took 0.9 to 1.1.
- With only one kind of example, as before the first grade, the SVM alone does as well as
  naive Bayes: on the 15 quick reviews, from no known papers and the title as question, the
  change is 0.0 [-4.1, 2.2] in reading to 95% and 0.3 [-0.4, 0.5] in ATD, and from three
  included papers -1.2 [-5.4, 1.1] and -0.0 [-0.8, 0.2].

The trial is not in the repo. It had `LinearSVC` of scikit-learn in the place of
`paper_survey.words`, fitted as `elas_u5` in `orders.py` is but on single words, and naive
Bayes while there was one kind of example. For the runs with all records `evals` left out
the reviews of more than 5000 of them.

## The order on the train split

The program at `57bb73a`, measured in the same way. The tool also prints the middle half
of the reviews, and all pairs.

| order | read to 95% | WSS@95 | recall@10 | recall@20 | ATD |
| --- | ---: | ---: | ---: | ---: | ---: |
| program | 22.0 [19.1, 27.6] | 73.0 [67.4, 75.9] | 73.3 [66.7, 79.7] | 92.3 [88.6, 95.8] | 7.8 [5.9, 9.6] |
| program at `95ee261`, by links | 76.4 [64.6, 83.1] | 18.6 [11.9, 30.4] | 41.9 [33.2, 52.3] | 60.0 [47.6, 66.2] | 26.4 [22.4, 30.7] |
| random | 93.2 [91.6, 93.7] | 1.8 [1.3, 3.4] | 9.8 [9.1, 10.5] | 20.7 [20.0, 21.2] | 49.7 [49.1, 50.4] |
| citation count | 81.6 [76.9, 85.0] | 13.4 [10.0, 18.1] | 10.8 [9.4, 15.0] | 25.9 [22.2, 30.0] | 40.4 [38.6, 43.9] |
| ASReview SVM | 22.1 [18.1, 26.9] | 72.9 [68.1, 76.9] | 71.9 [66.7, 81.5] | 93.1 [90.5, 96.2] | 7.8 [6.3, 9.4] |
| ASReview NB | 24.5 [21.0, 28.8] | 70.5 [66.2, 74.0] | 73.3 [66.2, 77.6] | 90.5 [86.2, 93.5] | 7.9 [7.3, 10.4] |

By how many of the included papers cite, or are cited by, another one, and by subject.
Read to 95%:

| reviews | n | program | random | citation count | ASReview SVM | ASReview NB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| all reviews | 91 | 22.0 [19.1, 27.6] | 93.2 [91.6, 93.7] | 81.6 [76.9, 85.0] | 22.1 [18.1, 26.9] | 24.5 [21.0, 28.8] |
| no included paper linked to another | 10 | 30.8 [7.8, 62.6] | 80.8 [64.0, 87.7] | 75.9 [66.7, 88.3] | 28.4 [9.6, 76.9] | 29.7 [6.7, 74.5] |
| less than half of them linked | 28 | 31.1 [21.4, 46.0] | 93.7 [92.0, 95.1] | 81.7 [77.9, 89.1] | 28.0 [20.1, 41.5] | 34.9 [24.8, 50.0] |
| half or more linked | 53 | 19.4 [16.0, 22.6] | 93.5 [90.4, 94.0] | 82.0 [74.9, 86.7] | 18.1 [14.5, 23.2] | 22.3 [16.7, 26.0] |
| Health Sciences | 43 | 20.2 [17.7, 23.1] | 93.5 [92.3, 94.2] | 80.7 [74.9, 88.2] | 20.5 [17.2, 25.8] | 23.4 [19.3, 28.8] |
| Social Sciences | 24 | 29.9 [22.5, 45.6] | 93.3 [88.1, 94.5] | 83.3 [70.5, 90.8] | 36.2 [21.7, 41.8] | 35.6 [25.1, 49.9] |
| Physical Sciences | 15 | 13.2 [9.5, 29.0] | 87.9 [86.1, 94.9] | 78.9 [71.7, 84.2] | 12.2 [9.6, 26.9] | 16.7 [9.0, 27.1] |
| Life Sciences | 9 | 31.7 [6.5, 44.4] | 93.5 [84.1, 95.1] | 82.0 [68.8, 86.9] | 17.2 [5.4, 72.3] | 24.3 [5.0, 72.6] |
| field Computer Science | 9 | 25.0 [4.7, 34.2] | 87.4 [83.3, 94.9] | 80.8 [71.7, 96.0] | 22.1 [9.6, 38.0] | 26.8 [6.7, 45.3] |

ATD:

| reviews | n | program | random | citation count | ASReview SVM | ASReview NB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| all reviews | 91 | 7.8 [5.9, 9.6] | 49.7 [49.1, 50.4] | 40.4 [38.6, 43.9] | 7.8 [6.3, 9.4] | 7.9 [7.3, 10.4] |
| no included paper linked to another | 10 | 15.2 [5.5, 32.8] | 49.5 [45.0, 57.4] | 52.3 [44.8, 58.9] | 12.7 [6.5, 32.5] | 16.3 [4.6, 34.7] |
| less than half of them linked | 28 | 10.8 [7.9, 15.0] | 49.6 [48.0, 51.8] | 37.6 [32.1, 46.3] | 11.6 [7.7, 14.3] | 12.0 [8.8, 15.3] |
| half or more linked | 53 | 5.8 [4.9, 8.0] | 49.7 [49.3, 50.4] | 39.3 [38.3, 42.8] | 6.3 [5.0, 7.8] | 7.3 [5.7, 9.3] |
| Health Sciences | 43 | 6.8 [5.7, 8.2] | 49.6 [48.8, 50.3] | 39.2 [34.3, 42.8] | 7.2 [6.0, 8.5] | 7.6 [6.9, 10.1] |
| Social Sciences | 24 | 10.8 [7.1, 14.8] | 49.4 [48.3, 52.3] | 44.2 [36.5, 53.3] | 11.4 [7.8, 14.5] | 13.3 [8.5, 15.5] |
| Physical Sciences | 15 | 5.5 [3.2, 9.2] | 50.4 [48.8, 56.9] | 40.7 [37.7, 44.8] | 5.6 [3.9, 9.4] | 6.0 [4.3, 10.8] |
| Life Sciences | 9 | 12.3 [3.1, 20.6] | 49.5 [46.6, 51.4] | 42.8 [27.2, 48.5] | 7.8 [3.3, 27.9] | 7.8 [3.7, 29.2] |
| field Computer Science | 9 | 5.8 [2.8, 13.6] | 53.9 [48.8, 59.0] | 40.7 [32.2, 45.2] | 6.7 [3.9, 13.3] | 7.6 [5.9, 16.9] |

What this says:

- The words of the graded papers close the gap to ASReview. The program reads
  about as much as the SVM until 95% are found, 0.2 [-0.7, 1.4] points more, and
  1.4 [0.0, 3.1] less than naive Bayes. By ATD it is level with the SVM, 0.1 [-0.1, 0.4]
  more, and a little ahead of naive Bayes, 0.8 [0.5, 1.4].
- Links add little to words where every paper has an abstract, as here, and more where
  many have none. On *all* records of the 15 quick reviews the program reads
  39.5 [33.7, 50.8] to 95% and has an ATD of 12.9, against 57.5 and 16.8 for the SVM and
  55.4 and 18.9 for naive Bayes. It reads less than the SVM in 10 of the 15, by
  6.8 [-1.4, 18.7], and its ATD is less in 13, by 2.4 [0.4, 5.7]. When the order was
  chosen, with naive Bayes, words without links read 5.9 [0.8, 6.9] more there.
- Links alone find the first papers well and the last ones badly, as a paper without a
  link waits at the end. `95ee261` had that order. Words helped in every group of
  reviews, and by ATD most where less than half of the included papers are linked.

What the words changed, with the median change, and in how many reviews it was for the
better and for the worse:

| measure | n | 95ee261 | 57bb73a | change |
| --- | ---: | ---: | ---: | ---: |
| read to 95% | 91 | 76.4 [64.6, 83.1] | 22.0 [19.1, 27.6] | -41.4 [-47.4, -34.9] 86:5 |
| WSS@95 | 91 | 18.6 [11.9, 30.4] | 73.0 [67.4, 75.9] | 41.4 [34.9, 47.4] 86:5 |
| recall@10 | 91 | 41.9 [33.2, 52.3] | 73.3 [66.7, 79.7] | 20.0 [15.4, 25.9] 80:4 |
| recall@20 | 91 | 60.0 [47.6, 66.2] | 92.3 [88.6, 95.8] | 26.7 [21.8, 31.8] 81:3 |
| ATD | 91 | 26.4 [22.4, 30.7] | 7.8 [5.9, 9.6] | -14.8 [-19.8, -12.8] 90:1 |
| read to 95%, no included paper linked to another | 10 | 73.5 [51.1, 84.5] | 30.8 [7.8, 62.6] | -27.1 [-49.3, -8.9] 9:1 |
| read to 95%, less than half of them linked | 28 | 91.2 [82.3, 94.1] | 31.1 [21.4, 46.0] | -49.3 [-67.2, -39.1] 27:1 |
| read to 95%, half or more linked | 53 | 64.6 [51.7, 76.1] | 19.4 [16.0, 22.6] | -37.1 [-45.0, -26.5] 50:3 |

### Papers without an abstract

In real surveys direct hits with only a title came late, one on datasets of code smells as
the 376th of 743. So on 2026-12-29 the cause was looked for, on all records of the train split:

- **The text that is missing.** With half of the abstracts taken away, the same included
  papers come later in 37 of 43 reviews, by 3.3 [1.7, 5.6] points in the median.
- **Not the links.** The first list has none, as nothing was traced yet. In the later ones
  they help: without them the papers of grade 4 and up of a list stand 1.1 to 2.2 times as far
  down.

Three other orders were tried on 22 reviews and then, by a rule written down before, on the 57
others of at most 6200 records. Against the order of today, from 3 known papers, 2 starts:

| place by words | place of included without an abstract | with one | found in the first 200 |
| --- | ---: | ---: | ---: |
| of the title among all titles, when there is no abstract | -0.0 [-0.2, 0.1] 31:24 | 0.2 [0.0, 0.3] 16:36 | 13:18 |
| the better of title and text | -0.0 [-0.4, 0.1] 29:26 | 0.2 [0.0, 0.4] 19:33 | 15:18 |
| among the papers of its kind, with or without an abstract | -1.0 [-1.6, -0.4] 44:12 | 0.5 [0.2, 1.1] 12:39 | 21:11 |

The last one brings those without an abstract up, and puts the others down by about as much.
What is found in the first 200 titles is not better by more than chance (p = 0.11), and from
the title as question alone it is 17:12. So the order stays. More would come of
abstracts from elsewhere than of another order. The trial is not in the repo.

## When to stop

`set-aside` leaves the rest of the list unread after enough papers in a row that do not
belong. What it finds and what a fixed number in a row finds, in the order of the program
on the same runs, each review with the mean over its starts:

| stop after | read | found | a tenth find less than | the worst finds |
| --- | ---: | ---: | ---: | ---: |
| 50 in a row | 20.5 [17.8, 26.6] | 93.8 [91.1, 96.2] | 65.7 | 5.0 |
| 100 in a row | 33.9 [28.8, 42.2] | 100.0 [97.0, 100.0] | 80.6 | 40.0 |
| 200 in a row | 55.9 [43.9, 75.2] | 100.0 [100.0, 100.0] | 92.6 | 57.5 |
| the program's rule | 62.1 [57.7, 66.3] | 100.0 [100.0, 100.0] | 96.2 | 86.7 |

- A fixed number in a row that is safe in one review misses much in another, as
  [Callaghan and Müller-Hansen 2020](https://doi.org/10.1186/s13643-020-01521-4) found
  too. After 50 in a row a tenth of the reviews have less than 66% of their papers.
- The rule of the program is their test, for 80% of the papers instead of 95%, and at
  least 50 in a row. Every review here has 80% or more, and 93% of them have 95%. Of the
  455 single runs one has less than 80%. The price is that 62.1% of the list is read, and
  91.5% or more in a tenth of the reviews.
- They also look back past a paper that belongs, over the last papers in every length. With
  at least 50 since the last one that belongs, that reads 63.0% in the mean and not 63.2,
  and finds the same. So the program keeps to the papers since the last one.
- What is found out of turn, as by a title, does not end the row. With 30% of the included
  papers found so, each at a random time before its turn, the 84 reviews of at most 4000
  papers read 64.1% in the mean, against 64.7 when each of them ends it. Both find 99.2%.
  Neither this trial nor the one before it is in the repo.
- Their test for 95% reads 95.2% of the list, so it saves nothing here. The few papers
  that most reviews include cannot show that so little is missed.
- 19 rules were tried on these reviews, in the order with naive Bayes, so the one chosen
  may look better here than it is. On all records of the 15 quick reviews it reads
  56.7 [49.7, 60.5], finds 97.3 [95.9, 97.8], and 92.5 in the worst.

### What the row counts

Here every included paper counts. A survey has grades, and up to 2026-12-29 a 3 ended the row,
though it is only cited. Now a 4 or a 5 does, or a 3 too where that lets the rest go sooner. Five
surveys that Claude made were read again to where each rule ends, asked after every 100
papers. The three newest have the place at which each paper was read. The lists of the two
before them were put in the order of the program again:

| the row ends at | titles read, of 22,542 | 4s and 5s missed, of 517 | 3s missed, of 1825 |
| --- | ---: | ---: | ---: |
| a 3 and up | 11,865 | 1 | 41 |
| a 4 and up, or a 3 where that is sooner (the program) | 9,588 | 4 | 114 |

- It reads less in each of the five, by 10% to 27%, and misses at most 2 of the 125 papers of
  grade 4 and up of a survey.
- Of the newest papers, from the last six months in a fast field and since 2021 or 2022 in the
  others, none with a 4 or a 5 is missed. Of the 3s among them 8 of 320 are, and 1 before, and
  of the 2s 207 of 1045, and 60 before.
- The row of a 4 alone is worse in a small survey. With 15 papers of grade 4 and up left in the
  three newest, drawn 20 times, it reads 19% to 51% more than that of a 3, as few finds can
  show little. The two together read no more than either.
- What a paper that nobody read would have got is not known, so these are misses among the
  papers that someone read. Both rules went by grades that Claude gave.
- The replay is not in the repo, as the surveys are not.

## When to stop searching

A survey calls its search done when nothing is left to trace and new searches found enough of
the papers of grade 4 and up again, and no new one. How many are enough is the same test as
above, on what searches return in place of what is read: 13 of 96, and 5 of 5. Before, new
searches had to return 100 papers of any kind.

The two surveys at `27c6f79` under [whole surveys](#whole-surveys) were taken for this.
Their searches were made again from the kept answers, 2000 times, each time in another
order. The table has how often each rule ended the search, and what
share of the papers of grade 4 and up that any search finds was held by then. Tracing is
left out. The replay is not in the repo, as the kept answers of S2 are not. For the last
three rows as many searches were mixed in that return 40 papers off
topic each:

| ends after | ended, code smells | held: median, a tenth less than | ended, testing | held |
| --- | ---: | ---: | ---: | ---: |
| 1 search without a new one | 100% | 30, 8 | 100% | 10, 2 |
| 100 papers without a new one | 100% | 80, 58 | 96% | 48, 12 |
| enough found again (the program) | 95% | 89, 72 | 0% | - |
| *with searches off topic:* 1 search | 100% | 8, 2 | 100% | 6, 2 |
| 100 papers | 100% | 22, 4 | 100% | 12, 4 |
| enough found again | 96% | 89, 72 | 0% | - |

- Searches off topic end the others sooner, and do nothing to this one.
- In the survey on testing 41 searches found 48 of the 79 papers of grade 4 and up, and
  citations the others. The last 16 searches found 8 again, where it takes 13. So it is not
  done, and this survey kept only 15 of the 48 papers that the experts included.
- What two searches in like words find is alike, so papers that no such words lead to stay
  unseen. No rule that looks at the searches can tell of these.
- Two surveys, graded by Claude, show how the rules differ and not how much a survey misses.

## What a wide search finds

`seed` takes queries, of which each returns the best 40 papers, and once the key terms of the
question: the 1000 most cited and the 1000 newest papers with one of them in the title or
abstract. This was measured on 2026-12-29. The reviews, the terms, the queries and the way to
count were fixed before the first search, but the terms of one review were mended after it:

- **Reviews.** Of the train split of SYNERGY+, those with 15 to 200 included papers and an
  abstract that says what they look for, in the order of a hash of their names. Four are on
  computer science or engineering: Greca_2023, Clarinval_2021, Sanchez-Acedo_2023 and
  Nobrega-Dos_Santos_2023. Five were planned, but two of the first six have no abstract, and
  no seventh was looked at. Four more are the first on social, health, life and other physical
  sciences: Quevedo_2023, Zanframundo_2022, Ruggeri_2019 and Kapuka_2021. The two that gave the
  idea are not among them.
- **Terms and queries.** A model wrote both from the title and abstract of the review: the one
  thing that it is about, or the two that it joins, with 4 to 10 names each, and 12 queries.
- **Reading.** In the order of the program, with the answers of the experts as grades (4, else
  2), to where its rule lets the rest go. Then one round of `trace` from what was found, and
  the same again.

Medians of the 8 reviews, at that point:

| | included read | of the 10 most cited | of the newest fifth | titles read |
| --- | ---: | ---: | ---: | ---: |
| queries and trace | 59.5% | 8.5 | 65.5% | 870 |
| queries, wide search and trace | 73.5% | 10 | 80.5% | 1725 |

- The queries alone hold 27% of the included papers, and 11% in the worst review. Trace mends
  much of it. A second round of it brings the first line to 68.5%, for 1095 titles.
- Taking all that has the terms, and not 2000 papers, finds 82% for 2425 titles.
- Six of the reviews join two things, and so did their terms. With the first alone, which
  matched 81,000 to 4.3 million papers, 25% are read before any trace, and 55% with both. Two
  questions that a session joined the same way lose by it: 20 of 42 are read in place of 36,
  and 13 of 48 in place of 20. What tells them apart is how many of the papers that the queries
  found come in: with both things more in the six, and fewer in the two. So `seed` narrows the
  terms only where that number rises. The two gave the idea, and their joined terms were looked
  for in kept papers and not by S2.
- The terms of one review, Greca_2023, were too wide. 97,505 papers had one, as "retest" is a
  word of psychology too, and of the 2000 that came in none was included. Without the most
  common ones it was 13%, and the table has it so. With the first ones it was not read to the
  end. Unless they do better, the 73.5% stays, but the share of the newest fifth could be 70%
  and the titles read 1850. Of the 451 papers that the queries found 3 were among the 2000 of
  the wide terms, and in the seven other reviews 14% to 56%. So `seed` says how many are, and
  how many papers show each name.

What this does not show:

- **That the newest have to be sought by their date.** The 2000 most cited did as well here,
  also on the newest fifth. Citation counts are of 2026, by when what was new for a review of
  2019 to 2023 has its citations. Who asks today what came out last month has none to go by. So
  that half rests on this reasoning, not on the numbers. The first evidence for it is one trial
  of the same day. A finished survey on speculative decoding, from 20 queries and two rounds of
  trace, had at least 20 papers of grade 3 and up from the last two months. The wide search
  brought 44 papers of these months that it had never seen, of which about 8 are on its question
  by title and abstract. The model that built the search judged these, and knew which were new.
- Citation counts of today also flatter the search for the most cited.
- A paper that no expert judged counts as wrong, so the titles read are an upper bound.
- 8 reviews, and terms by one model. Another choice of terms finds other papers.

## The grades

`sheet REVIEW` draws up to 70 included and 70 rejected records with an abstract, mixes
them, and writes them with the question, scope and criterion of the review (from
`frames.json`) and the rules for grades of today's `SKILL.md`. The answers go to a file of
their own. Then tell a fresh Claude session, one for each grader, with the paths that the
command prints and `a`, `b`... for GRADER:

> Read SHEET and do what it says. Write the answer to GRADES. Open no other file.

`grades` scores all that is there. AUC is how often an included paper has the higher grade
of the two, against a rejected one. From 3 up a paper is in the survey:

| review, grader | included | rejected | AUC | included at 3+ | rejected at 3+ | included at 4+ | rejected at 4+ |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Greca_2023 | 24 | 70 | 0.907 | 100% | 31% | 67% | 11% |
| Clarinval_2021 | 19 | 70 | 0.987 | 95% | 3% | 79% | 0% |
| van_Heugten_Breurkes_2022 | 13 | 70 | 0.955 | 100% | 16% | 62% | 3% |

These are for the rules that also give a 4 to an idea that opens a new direction, with one
grader each. Before they did, the numbers were the same within a few points, with 1 of the
56 included papers lost as now. How many new directions they let in, these reviews cannot
tell, as experts did not mark any. On 31 recent papers on speculative decoding, 6 of the 16
with an idea of another kind got a 4 or more under both rules, and of the 15 variants 8 and
not 9. The builder of the rule sorted these by hand. On 60 others, a third each of what a
survey had given a 2, a 3 and a 4, 16 got a 4 or more and not 25: the rule is stricter, and
does not show that it finds more new ideas.

Since then the rules lost a half sentence, that a 3 puts off the end of the reading, as it
seldom does now. The grades were not measured again after that.

The rules before 2026-12-29 said to give a 3 when in doubt. Then all 56 included papers had
3 and up, and of the rejected 33% and 40% (two graders of Greca_2023), 7% and 26%. With a 2
when in doubt, 3 of the 56 were lost, all on the question without an abstract that showed
the criterion.

- These are 3 reviews, all on computing, and 56 included papers.
- Only title and abstract were graded, where the experts read full texts. These first
  sheets were made by hand, with abstracts cut at 1,600 characters.
- The rejected ones are a sample, 70 of each review, and the included ones are far more
  common on a sheet than in a search. So the share at 3+ is not that of a survey.
- Claude may know the reviews, or what they cite, from its training.

## Whole surveys

`frames.json` has a question, a scope and a criterion for two reviews on computer science,
under `surveys`, from their titles and abstracts alone. Run the skill on one in a fresh
session, to the end, and at its check-ins only say to go on. `recall REVIEW DIR` then says
how many of the papers that the experts included are at each grade, set aside unread,
outside the years or never seen, and names the missed ones. It also says how large the
survey is, as one that keeps everything would miss nothing, and what it has of the 10
most cited of these papers.

Each of the two was made four times on 2026-12-29, by a fresh session each time, as the
skill changed. *Core* is the 10 papers that the experts included and that the most others
cite, by the counts in the data, which stay as they are:

| review | skill at | found | core found | core kept | at 3+ | at 4+ | kept, of all papers |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Zakeri-Nasrabadi_2023a, datasets of code smells, 42 included | `15cae23` | 38 | 10 | 9 | 31 | 23 | 475 of 5228 |
| | `27c6f79` | 41 | 10 | 10 | 32 | 13 | 340 of 4751 |
| | `07d223c` | 41 | 10 | 9 | 32 | 21 | 395 of 4717 |
| | `394f471` | 41 | 10 | 9 | 33 | 22 | 464 of 5551 |
| van_Heugten_Breurkes_2022, unit and acceptance testing, 48 included | `15cae23`, then `db5d4b0` | 28 | 7 | 6 | 22 | 13 | 849 of 5172 |
| | `27c6f79` | 23 | 6 | 4 | 15 | 10 | 428 of 4913 |
| | `07d223c` | 28 | 9 | 6 | 21 | 10 | 686 of 6839 |
| | `394f471` | 34 | 10 | 6 | 21 | 10 | 616 of 8068 |

- **What the sessions were told.** On code smells, the question, the scope and the start of
  the criterion of `frames.json`, as the words of the user, who was away. On testing, not
  the frame but one line: how the practices of automated unit testing and automated
  acceptance testing compare, in studies relevant to industry, up to 2022, without
  literature reviews. The check-ins were answered with "go on like this", whatever they
  proposed. The first session on testing had a newer skill from its first trace on.
- **What changed.** `27c6f79` named the threads before the first search, had Crossref for
  missing reference lists, and another meaning of a 3. `07d223c` added the wide search on
  the key terms and a 4 for new directions. `394f471` let the program choose between the
  terms alone and narrowed, and ended the reading by papers of grade 4 and up.
- **On testing the last session found more than the first and kept no more**: 34 papers and
  all of the core, against 28 and 7, and of these 21 and 6, against 22 and 6. Of what it
  read and left out, much is on the generation of tests, on mutation testing and on
  safety. Its check-in had proposed to leave out the first, as others did, and got its "go
  on". A user who knows the field could have said no.
- **One run each.** Sessions differ, so a difference of a few papers says nothing, and none
  of this shows which change did what. The two reviews also suggested some of the changes.
- The last session on testing stopped after six rounds and said that it was not done:
  citations led to nothing new, and its searches still did.

How to read such numbers:

- A paper that is not on the list of the experts is not wrong. They had strict criteria, a
  date limit and a search of their own.
- The review itself and papers from after its year do not count. When the survey followed
  the references of the review, it had the list, and the command says so.
- *Never seen* includes papers that Semantic Scholar does not hold. Only asking it would
  tell the two apart, and this does not.
- Papers are the same by DOI or by title, and of several records of one the best graded
  counts. A paper whose record in the survey has another DOI and another title counts as
  never seen. So does one with a title too short to tell papers apart, such as "Editorial",
  when the DOI does not match. Look the missed ones up.

### A field that moves fast

No experts' list says what the state of the art was last month. So a fresh session made
a whole survey at `07d223c`, on a field that played no part in the work: how close
diffusion language models are to autoregressive ones, core, state of the art and new
directions. Then another session, which had not seen it, wrote its own list from the web
first (10 core papers, 8 results or systems, 8 new directions), and only then opened the
survey and checked 15 claims in their sources.

- **Found:** every paper of that list, two of them graded 2. The survey also had five that
  the checker's list should have had.
- **True:** no invented paper or link, and no headline number copied wrong. One general
  sentence was false. Six more claims had right numbers and misled, three of them by
  leaving out an objection that the survey's own notes held.
- **Missing in the text:** which diffusion model leads, and two busy lines of new work whose
  papers were in the survey.
- Two of its seven new directions came in only by the second look at the newest papers and
  at the closest calls. That look is a step of the skill since `9574652`.

Step 6 of the skill was changed after this (`1657fa4`): rules for the two sections, and a
stranger who checks them before the summary is handed over. Written again by the new rules,
the two sections still had 25 faults by that check, such as a leader that three papers of
the survey itself beat. So the check is a step of its own, and the rules do not replace it.
No whole survey has been made with that step yet. Checker and survey are both by Claude,
so what both overlook does not show.

## Limits of the order

- The papers come from a keyword search and are all on the list from the start. In a
  survey, search and tracing bring them in over time, and those that tracing brings have
  a link. So this measures the order, not what tracing finds, and has more papers without
  links than a survey does.
- All citations of an included paper become known. `trace` passes over papers that very
  many others cite, and enters only so many per paper and direction, unless told otherwise.
- The data has no question of a review, so the program gets none. In a survey the question
  and the searches help it before the first grades.
- Stopping was measured on one list. In a survey each round of tracing brings a new one,
  and each of them may end early.
- Mostly medicine and psychology. Computer science has 9 reviews in the train split and
  6 in the test split.
- Experts decided on full texts, by strict criteria. A survey takes a paper for being
  useful, and has grades where this has yes and no.
- Citation counts are those of 2026, not of when the review was made.
- Of your own survey only the papers that someone judged are used. You judged them in
  the order of the program, which favors it.
