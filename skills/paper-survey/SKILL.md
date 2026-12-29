---
name: paper-survey
description: Survey a research direction. Build a cached citation graph, triage and trace it to saturation, deep-read the core, and write the summary and an interactive atlas.
disable-model-invocation: true
---

# Paper survey

**You find; the human steers and reads.** The human sets the question, the scope and the
papers that must be in, steers at two check-ins (step 3), and corrects the result at the
end. You grade every paper yourself and run all the rest without a stop. Ask in between
only when the direction truly branches, once and with all the options.

**Never wait where nobody is.** In a headless run, where you may have no tool to ask with,
or when a question is refused or comes back without an answer, go on with what you
recommend, and say so in the summary.

## The program

Every step below names a command of one program, run as

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/survey.py" COMMAND DIR ...
```

`--help` lists the commands, and `COMMAND --help` explains one and its flags. A `next:`
line in the output is the command to go on with. DIR is the folder of the survey, which
the human names (say `./survey-spec-decoding`). The program looks after the files in it;
you write only `SUMMARY.md`, `atlas.json` and the text of `notes/`.

**First run `check`.** It says whether the Semantic Scholar (S2) key works. If it does
not, stop and tell the human what it said, with the path of the README it names: the
section "Set up your Semantic Scholar key" there has the commands to run in their own
terminal. Never ask for the key in the chat, where it would stay on record. If it says
that S2 is busy, the key is fine: tell the human, and run it again in some minutes.

S2 allows one request a second and refuses many when it is busy, so searches and traces
may take minutes; run a long one in the background. The program waits out a refusal by
itself. When it says `stopped`, S2 did not answer or refused the key: tell the human
which, and once `check` passes run the `next:` command, which goes on from there.

## 1. Agree on the frame

Look in the working directory for surveys and notes already written: the papers they
cite are must-includes, and what they cover narrows the question. Then settle with the
human, recommending an answer to each: the question in a line or two, what is in and out
of scope, from which years, the must-include papers, what the result is for, and what
makes one paper on the topic matter more to them than another. Scope found late costs a
second survey, so do this however briefly they asked. A question that compares two things
takes a survey of each: say so, and ask whether one would do.

`init DIR` records it, and adds to it when you run it again:

```bash
python3 .../survey.py init DIR --question "What keeps speculation fast in big batches?" \
  --scope "In: LLM serving. Out: training, vision." --years 2019- \
  --target "our vLLM server" \
  --criterion "Measured at batch 32 and up" --criterion "Runs on one GPU" \
  --field "Batch result:speedup by batch size, with model and hardware" \
  --facet "control=fixed,adaptive:whether the draft length changes at run time"
```

Judge papers against the scope, the target, which is the system or experiment the survey
serves, and the criteria. Word these in the terms of the topic, as the lists go by their
words too: "industrial case study" brings up any industry. To change them give them all,
as they replace those from before. The years need no judging: the program leaves papers
from outside them out, but for those that `seed --id` names. Every note answers the
fields in words, and a facet with one of its values.

Done when the human has confirmed the question, scope, years, criteria and must-includes
as you stated them back, and `init` holds the first four.

## 2. Seed

`seed DIR --query "..." --query "..."` with several distinct phrasings, since other
words surface other subfields, and `--id` for each must-include paper, which the lists
then mark. Read one that S2 does not have by yourself, and name it in the summary.

Then, and again after each trace, `dupes DIR` lists records that are, or may be, one
work, so that you judge it once. `merge DIR` folds the certain ones; check each group
that is only alike, and fold a real one with `merge DIR ID ID`.

## 3. Triage

`show DIR frontier` lists what nobody has judged, the most promising first: papers tied
to the survey, and papers that read like those you graded 3 and up and unlike those you
graded lower. Every batch of grades makes the order better, so read fifty or so from the
top with `--top`, record all their grades in one call, and list again. The first list
goes by the question, the target, the criteria, the searches and the must-includes.

Judge by title, and by abstract with `show DIR frontier --full`. The criteria, which every
list shows, say what the question asks for, and a paper gets one grade, for how much it
matters to that:

- **5** answers the question itself, which for a comparison takes both sides: the survey
  would be wrong without it.
- **4** bears on the answer: a method, a result or a foundation that the answer needs.
- **3** you would cite in the answer as one more case or as background, and it stands
  without it.
- **2** is near the topic and adds nothing to the answer, or the scope leaves it out, as
  it may a literature review.
- **1** is off topic.

From 3 up a paper is in the survey: it needs a thread, lifts papers like it in the list
and puts off the end of the reading. From 4 up `trace` follows its citations. When a
paper is on the question and its abstract does not show that it meets the criteria, give
the 3, as the full text may. When it only shares words with the question, give the 2.
Record grades in batches:

```bash
python3 .../survey.py triage DIR <<'END'
1a2b3c4d 5 A
5e6f7a8b 2
END
```

Define threads, the sub-topics of the survey, as soon as clusters show
(`init DIR --thread ID:NAME`), and give every paper in the survey one: each thread gets
its own reader and its own lane of the atlas.

A long tail may stay unread. After enough papers in a row, from the top of the list, that
held nothing for the survey, the `next:` line names `set-aside DIR`: the rest gets a 1 and
counts as never read, and the coverage says what that rests on. The more you have found,
the fewer in a row are enough. The count stops at the first paper that you pass over, so
grade the top of the list without gaps. Two flags do not wait for it: `--reviewed` when
you read every title that is left and none matters, and `--early` when the human wants a
small survey.

When the question, scope, target or criteria change, the grades from before are in doubt,
and `show DIR regrade --top 50` lists them, the likeliest to change first. Grade every
paper listed, the same again if it holds, until two lists in a row move none in or out of
the survey. Then `init DIR --grades-hold` keeps the rest. That order does not know the
scope, so find what a wider one lets in with `--title WORDS`. When only the wording
changes, give `--grades-hold` along with it.

Done when the frontier is empty, no grade is in doubt, and a check-in that is due is over.

### Check in, twice

Stop when the first searches are graded, before you trace anything, and again when the
first traced round is graded, unless the human asked for no stops. The `next:` line does
not know of this and names the step after it. `show DIR survey --min-grade 4` has the
papers, and `show DIR left-out --min-grade 2 --top 15` the closest calls. Say on one
screen:

- the question and the criteria, as you read them now;
- the most important papers so far, by thread, with a clause each on why it matters;
- the closest calls that you left out, and why;
- two or three searches you would add, and what you would narrow or widen.

End with one question that "yes" can answer: whether to go on as you recommend. The human
may instead raise or lower papers, change the question, scope, years, target or criteria,
add or drop searches, or say how wide to go. Do that with `init` first, as a grade counts
for the question of its time, then `triage`, then `seed`, and go on from the `next:` line.
Other years put no grade in doubt, but the searches have to be made again.

## 4. Trace, and repeat

`trace DIR` follows the citations of the new papers of grade 4 and up: backward to the
foundations they share, forward to who built on them. What it finds is the next
frontier. Go back to step 3 until `status DIR` says SATURATED. It does when two ways to
find papers have run dry: no paper of grade 4 and up is left to trace, and since the last
new one of these came in, new searches returned enough papers, known or not.

- **Search again once nothing is left to trace**, as the `next:` line says: in words that
  the papers of grade 4 and 5 use and no search had yet. Do it sooner when many papers
  have no reference list, which publishers often withhold: a trace then finds only who
  cites them.
- **Claim saturation only when `status` does**, and check it first: the top of
  `show DIR hubs`, what the survey cites most, should be papers that are in it, or that
  you have a reason to leave out.
- **Watch for drift**: a round whose new papers all belong to one downstream sub-field
  that cites the topic but does not answer the question. List the cluster with
  `show DIR frontier --title WORDS`. No paper of it bears on the answer, so none gets
  more than a 3, and `trace` leaves them alone.
- **Stop after 6 rounds.** Not saturated by then means the question is too broad:
  narrow it with the human.
- **You may stop sooner** when the human wants a small survey, or when each step in
  `status` brings few new papers for what it looked at. Empty the frontier first, with
  `set-aside DIR --early` if need be. Leave the "not saturated" that the coverage then
  has, and say beside it why you stopped.
- When arXiv did not answer, run the command it prints later.

## 5. Read the core

`show DIR survey --to-read` ranks what nobody has read in depth: by grade, and within a
grade by the ties to the rest of the survey. `--min-grade N` cuts the list, and `--by
foundations` or `--by recent` changes the order within a grade. How often the world
cites a paper is shown and never counts, as it says little about your question. Choose
the top, and add what a ranking cannot judge: a central paper of every thread, and the
strongest **counter-papers**, since a set of supporters only confirms itself. Most of
the survey stays unread.

`note DIR ID ID` makes a note for each paper you chose. A reader gets every unread note
of a thread, 6 to 10 of them, because one who holds a whole cluster sees where its papers
disagree. Start all readers at once, one subagent per thread, each with the output of
`brief DIR THREAD` word for word. `--focus` adds what matters most; a question in it needs
a `--field` of `init DIR` as well, for the answer to have a place in the notes. Each
reader also names what its papers build on and the survey may lack: bring it in with
`seed DIR --title TITLE`, grade what is new, and judge again what it says was found
before and left out. With a new 4 or 5 the search is open again, so go on from the
`next:` line of `status DIR` before you write.

If the question touches tools, systems or practice, start one more with
`brief DIR --web`: citations never lead to documentation, blogs and benchmark suites. It
writes `web-sources.md`.

Done when `check-notes DIR` passes; it also records what was read. If a reading changes
the question, go back to step 3.

## 6. Write SUMMARY.md

One coherent account of the field as it stands, with these sections:

- **Reading list**, first, as this is what the human came for: the papers to read
  themselves, in reading order, from the core and the counter-papers. For each, why it
  matters, what to look for, its year, and whether it is read for the idea (old, its
  numbers dated), the evidence (recent) or the framing.
- **The direction**: the problem, why it matters, the threads.
- **Foundations**: the hubs that are in the survey, a line each.
- **Key papers**: claim, evidence and place in the field, from the notes.
- **Open questions**: what is still moving.
- **Possibilities the survey opens**: untested directions, best supported first.
- **Coverage**: the block that `status DIR --provenance` prints, and by name what has
  grade 4 and up but was not read in depth, and what S2 lacks. Also what the human
  changed at a check-in, or that nobody was there to answer.

Write Open questions and Possibilities as numbered lists (`1. **Title.** body`, citing
notes as `@key`), which the atlas shows as cards.

Check every number in the reading list against its source, or mark it as one reader's.
Abstracts and S2 metadata only filter: counts lag, summaries are machine-made, and
retractions are not flagged. State how old each claim is, and follow an old key paper
forward to see whether its result held up.

Hand it over for correction: the reading list, how you graded, and how many papers were
never read even by title. Offer next steps only as possibilities.

## 7. Atlas, if the human wants a map

`atlas DIR` builds `atlas.html`, an interactive page of every paper in the survey: a
timeline with a lane for each thread, and a ranked list. The larger a mark, the higher
the grade; one with a thin line and a grey label was not read in depth. The page opens at
grade 4 and up, and the reader can cut it to the 5s or show all.

The command says which of the other views are missing and how to fill them. What only you
can write goes into `atlas.json`, from the findings in the summary and citing note keys
(`note-find DIR TEXT` looks one up). `atlas --help` shows its format with an example, and
`atlas DIR` names every mistake in it at once. Map a facet to the shape of a marker and
one to its ring. Done when it says `standard views: all present`. Give the human the
path, and the author records it says to check.

**Publish only when asked**, and the page as it is. Before you update a published one,
save the live page and see with `atlas-diff DIR PAGE` that only what you meant changes.
Whatever is published from a survey credits Semantic Scholar, as its licence requires:
the page does so by itself. The page holds the abstracts, which keep licences of their
own.
