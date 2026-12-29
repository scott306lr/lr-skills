---
name: paper-survey
description: Survey a research direction. Build a cached citation graph, triage and trace it to saturation, deep-read the core, and write the summary and an interactive atlas.
disable-model-invocation: true
---

# Paper survey

**You find; the human steers and reads.** The human settles the frame with you (step 1),
steers at two check-ins (step 3), and corrects the result at the end. You grade every
paper yourself and run the rest without a stop. Ask in between only when the direction
truly branches, once and with all the options.

**Never wait where nobody is.** When a question gets no answer, as in a headless run, go
on with what you recommend, and say so in the summary.

## The program

Every step below names a command of one program, run as

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/survey.py" COMMAND DIR ...
```

`--help` lists the commands, and `COMMAND --help` explains one and its flags. A `next:`
line in the output has the command to go on with, without that path. DIR is the folder of
the survey, which the human names (say `./survey-spec-decoding`). The program looks after
the files in it; you write only `SUMMARY.md`, `atlas.json` and the text of `notes/`.

**First run `check`.** It says whether the Semantic Scholar (S2) key works. If it does
not, stop and tell the human what it said: the README it names has the commands to run in
their own terminal. Never ask for the key in the chat, which is kept. If it says that S2
is busy, the key is fine: run it again in some minutes.

When S2 is busy the program waits and asks again, so searches and traces may take minutes:
run a long one in the background. When it says `stopped`, S2 did not answer or refused the
key: tell the human which, and once `check` passes run the `next:` command.

## 1. Agree on the frame

Look in the working directory for surveys and notes already written: the papers they cite
are must-includes, and what they cover narrows the question. Then settle with the human,
recommending an answer to each: the question in a line or two, the threads, what is in and
out of scope, from which years, the must-include papers, what the result is for, and what
makes one paper on the topic matter more to them than another. Scope found late costs a
second survey, so do this however briefly they asked. To compare two things takes a survey
of each: say so, and ask whether one would do.

**Threads** are the sub-topics that a good answer has to cover. Name those you expect
before you search, as a survey holds little on what nobody searched for. Each gets its own
searches, reader and lane of the atlas. When papers show a better one, `init DIR --thread
ID:NAME` adds it, or gives an ID a new name.

`init DIR` records it, and adds to it when you run it again:

```bash
python3 .../survey.py init DIR --question "What keeps speculation fast in big batches?" \
  --scope "In: LLM serving. Out: training, vision." --years 2019- \
  --thread "A:Draft length" --thread "B:Batch scheduling" --target "our vLLM server" \
  --criterion "Measured at batch 32 and up" --criterion "Runs on one GPU" \
  --field "Batch result:speedup by batch size, with model and hardware" \
  --facet "control=fixed,adaptive:whether the draft length changes at run time"
```

Judge papers against the scope, the criteria and the target, the system or experiment that
the survey serves. Word these in the terms of the topic, as the lists go by their words
too. The program leaves out papers from outside the years, but for those that `seed --id`
names. Every note answers the fields in words, and a facet with one of its values.

Done when the human has confirmed all of it as you stated it back, and `init` holds all
but the must-includes.

## 2. Seed

`seed DIR --query "..." --query "..."` with 2 to 4 words each, as a long phrase finds next
to nothing. Search every thread at least once, in the words of that sub-topic, and the
question itself in several phrasings. Give `--id` for each must-include paper, which the
lists then mark.

If the question touches tools, systems or practice, start a subagent along with the first
searches, on the output of `brief DIR --web`: citations never lead to documentation, blogs
and issue threads. It writes `web-sources.md` and names papers that several sources
rely on. Look these up with `seed --title` before the first check-in, to see that none is
missing or graded too low. A web source is never graded or counted.

## 3. Triage

`show DIR frontier` lists what nobody has judged, the most promising first. Grade a whole
list in one call and list again, as every batch makes the order better.

Judge by title, and where that does not settle it by abstract: `show DIR ID ID`. The
criteria, which every list shows, say what the question asks for, and a paper gets one
grade, for how much it matters to that:

- **5** answers the question itself, which for a comparison takes both sides: the survey
  would be wrong without it.
- **4** bears on the answer: a method, a result or a foundation that the answer needs, or
  an idea that opens a new direction for it. Such an idea needs a first result or argument
  and no win, but a variant of a known one opens nothing.
- **3** you would cite in the answer as one more case or as background, and it stands
  without it.
- **2** is near the topic and adds nothing to the answer, or the scope leaves it out, as
  it may a literature review.
- **1** is off topic.

From 3 up a paper is in the survey: it needs a thread (a new one if none fits), lifts
papers like it in the list and puts off the end of the reading. From 4 up `trace` follows
its citations. When a paper is on the question and its abstract does not show that it
meets the criteria, give the 3, as the full text may. When it only shares words with the
question, give the 2. Record grades in batches:

```bash
python3 .../survey.py triage DIR <<'END'
1a2b3c4d 5 A
5e6f7a8b 2
END
```

A paper on the question that has no abstract gets a 3 too, unless its title alone shows a 4
or 5. A list ends with an ID like `rest-9c0d`: once you have read every title, a last line
`rest-9c0d 1` grades all on it without a line of their own.

A long tail may stay unread. After enough papers in a row, from the top of the list, that
held nothing for the survey, the `next:` line names `set-aside DIR`: the rest gets a 1 and
counts as never read. The row ends at the first paper you pass over, so leave no gaps. Two
flags do not wait for it: `--reviewed` when you read every title left and none matters,
and `--early` when the human wants a small survey.

When the question, scope, target or criteria change, the grades from before are in doubt,
and `show DIR regrade` lists them, the likeliest to change first. Grade every paper
listed, the same again if it holds, until two lists in a row move none in or out of the
survey. Then `init DIR --grades-hold` keeps the rest; give the flag at once when only the
wording changes. The order of `regrade` misses what a wider scope lets in: find it with
`--title WORDS`.

Once the frontier is empty, `dupes DIR` lists records that are, or may be, one work.
`merge DIR` folds the certain ones. Check each other group, and run the one of its two
commands that fits.

Done when no grade is in doubt either, and a check-in that is due is over.

### Check in, twice

Stop when the first searches are graded, before you trace, and again when the first traced
round is graded, unless the human asked for no stops. The `next:` line does not know of
this. `show DIR survey --min-grade 4` has the papers, `status DIR` how many each thread
has, and `show DIR left-out --min-grade 2 --top 15` the closest calls. Say on one screen:

- the question and the criteria, as you read them now;
- the most important papers, by thread, and in a clause why;
- how many papers each thread has, and why a thin one is thin;
- the closest calls that you left out, and why;
- what the web adds, in a line;
- two or three searches you would add, and what you would widen. Propose to narrow only
  where the scope or a wish for a small survey asks for it, with how many papers that
  drops.

End with one question that "yes" can answer: whether to go on as you recommend. When the
human changes something, run `init` first, as a grade counts for the question of its time,
then `triage`, then `seed`, and go on from the `next:` line.

## 4. Trace, and repeat

`trace DIR` follows the citations of the new papers of grade 4 and up: backward to the
foundations they share, forward to who built on them. Go back to step 3 until `status DIR`
says SATURATED: the lists were read to where `set-aside` lets the rest go, no paper of grade
4 and up is left to trace, and searches since the last new one found so many of them again
that others would have shown, if many were missing.

- **Search again once nothing is left to trace**, in words that the papers of grade 4 and
  5 use and no search had yet. One that misses the topic counts for nothing. Do it sooner
  when many papers have no reference list, as `trace` then finds only who cites them.
- **Claim saturation only when `status` does**, after a second look at the core: judge by
  abstract what `show DIR hubs --top 150`, the papers the survey cites most, has on the
  question below grade 3.
- **Watch for drift**: a round whose new papers all belong to one sub-field that cites the
  topic but does not answer the question. Give none more than a 3, so that `trace` leaves
  them alone; `show DIR frontier --title WORDS` lists them.
- **Stop after 6 rounds.** Not saturated by then means the question is too broad: narrow
  it with the human.
- **You may stop sooner** when the human wants a small survey, when the steps in `status`
  bring few new papers, or when fewer than 5 have grade 4 and up, too few to tell by.
  Empty the frontier first, if need be with `set-aside DIR --early`, and say beside the
  "not saturated" of the coverage why you stopped.
- When Crossref or arXiv did not answer, run the command it prints later.

## 5. Read the core

`show DIR survey --to-read` ranks what nobody has read in depth by grade, and within a
grade by ties to the survey, which favor old papers. Choose from each, for every thread,
down to the 4s:

- **core papers**, first in their grade with `--by foundations`;
- the **state of the art**: what recent comparisons and `web-sources.md` find best, and
  those comparisons, above all by people with no method in them;
- **new directions**: papers that start something, whatever their grade. Read the titles
  of `--by recent --top N`, as far back as is recent in the field, and the first of
  `show DIR left-out --min-grade 2`. Give a 4 to what does so by its abstract;
- the strongest **counter-papers**, since a set of supporters only confirms itself.

`note DIR ID ID` makes a note for each. Start one subagent per thread, all at once, each
with the output of `brief DIR THREAD` word for word: one who reads the 6 to 10 papers of a
thread sees where they disagree. `--focus` adds what matters most; a question in it needs
a `--field` of `init DIR` too. Readers also name what the survey may lack: bring it in
with `seed DIR --title TITLE`, grade it, and judge again what was left out. After a new 4
or 5 go on from the `next:` line of `status DIR` before you write.

Once the core is read, with a `web-sources.md`, give out `brief DIR --web` again: it has
the papers' claims held against today's docs.

Done when `check-notes DIR` passes, which records what was read. If a reading changes the
question, go back to step 3.

## 6. Write SUMMARY.md

One coherent account of the field, which tells each paper once after the reading list:

- **Reading list**, first: the papers for the human to read, in order, from the four kinds
  of step 5. For each, why it matters, what to look for, its date, and whether to read it
  for the idea, the evidence or the framing.
- **The field**: the answer in short, why it matters, the threads.
- **State of the art**: what leads today in each setting that matters, by what result,
  setup and baseline, who measured it (its authors or others), when, and what practice
  uses. Where results do not compare, say so and name no winner. Without benchmarks: the
  best supported practice.
- **Core papers**: what the field builds on: claim, evidence and whether it held up.
- **New directions**: what recent papers have started, though it may win nothing yet: what
  is new, what it could open, its support, above all from a second group, and what stands
  in its way.
- **Open questions**: where papers disagree and what nobody has tried, best supported
  first, each with what would settle it.
- **Coverage**: the block that `status DIR --provenance` prints, and by name what has
  grade 4 and up but was not read in depth, what S2 lacks, and what the human changed.

State of the art, New directions and Open questions are numbered lists (`1. **Title.**
body`, citing notes as `@key`), which the atlas shows as cards. What the web adds goes
where it bears on the answer, marked "web", with link, date and reliability.

Check every number in the first three sections against its source, or mark it as one
reader's or an abstract's. Abstracts and S2 metadata only filter: counts lag, summaries
are machine-made, and retractions are not flagged.

Hand it over for correction: the reading list, how you graded, and how many papers were
never read even by title.

## 7. Atlas, if the human wants a map

`atlas DIR` builds `atlas.html`, an interactive page of the survey and of what the web
says, and tells how to fill missing views. What only you can write goes into
`atlas.json`, from the summary, citing note keys (`note-find` finds one). `atlas --help`
shows its format. Map one facet to the marker's shape, one to its ring. Done when it
says `standard views: all present`. Give the human the path and the author records to
check.

**Publish only when asked**, and the page as it is. Before you update a published one,
save the live page and see with `atlas-diff DIR PAGE` that only what you meant changes.
Whatever you publish must credit Semantic Scholar, as the page does. Its abstracts keep
their own licences.
