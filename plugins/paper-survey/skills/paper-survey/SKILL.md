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
the survey, which the human names. The program looks after the files in it; you write only
`SUMMARY.md`, `atlas.json` and the text of `notes/`.

**First run `check`**, without a DIR. It says whether the Semantic Scholar (S2) key works.
If not, stop and tell the human what it said: the README it names has the commands for
their own terminal. Never ask for the key in the chat, which is kept.

When S2 is busy the program asks again, which may take minutes: run a long search or trace
in the background. When it says `stopped`, S2 did not answer or refused the key: tell the
human which, and once `check` passes run the `next:` command.

## 1. Agree on the frame

Look in the working directory for surveys and notes already written: the papers they cite
are must-includes, and what they cover narrows the question. Then settle with the human,
recommending an answer to each: the question in a line or two, the threads, what is in and
out of scope, from which years, the must-include papers, what the result is for, and what
makes one paper on the topic matter more to them than another. Scope found late costs a
second survey, so do this however briefly they asked.

**Threads** are the sub-topics that a good answer has to cover. Name them before you
search, as a survey holds little on what nobody searched for. Each gets its own
searches and lane of the atlas. When papers show a better one, `init DIR --thread ID:NAME`
adds it, or gives an ID a new name.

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

When the human says, now or later, that the map is to stay on their computer, write that
at once under `## Coverage` in `SUMMARY.md`: step 7 goes by it, maybe in another session.

Done when the human has confirmed all of it as you stated it back, and `init` holds all
but the must-includes.

## 2. Seed

`seed DIR --query "..." --query "..." --terms "NAME, NAME"` searches in two ways:
- **10 to 12 queries** of 2 to 4 words: each thread in its own words, and the question in
  several phrasings. Each has a word of the topic, as "shotgun surgery detection" brings
  surgery.
- **The key terms, once**, for the most cited and the newest papers that have one: every
  name of the thing that the question is about, or of all that it compares. Never the
  method, the kind of study or a word with other uses.

`seed DIR --id ID` adds a must-include paper.

If the question touches tools or practice, start a subagent with the first searches, on
the output of `brief DIR --web`, for what no citation leads to. It writes `web-sources.md`
and names papers that several sources rely on. Look these up with `seed --title` before
the first check-in.

## 3. Triage

`show DIR frontier` lists what nobody has judged, the most promising first. Grade a whole
list in one call and list again, as every batch makes the order better.

Judge by title, and where that does not settle it by abstract: `show DIR ID ID`. The
criteria, which these lists show, say what the question asks for, and a paper gets one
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

From 3 up a paper is in the survey: it needs a thread (a new one if none fits) and lifts
papers like it in the list. From 4 up `trace` follows its citations. When a paper is on
the question and its abstract does not show that it meets the criteria, give the 3, as the
full text may. When it only shares words with the question, give the 2. Record grades so:

```bash
python3 .../survey.py triage DIR <<'END'
1a2b3c4d 5 A
5e6f7a8b 2
END
```

A paper on the question that has no abstract gets a 3 too, unless its title alone shows a 4
or 5. A list ends with an ID like `rest-9c0d41e7`: once you have read every title, a last
line `rest-9c0d41e7 1`, or `2`, grades all without their own line. Only the 2s get the
second look of step 5, which finds core papers and new directions.

A long tail may stay unread. After enough titles in a row from the top without a 4 or 5,
the `next:` line names `set-aside DIR`: the rest gets a 1 and counts as unread. First
grade what `show DIR frontier --title WORDS` finds by words of the topic, in other
languages too. The row ends at the first paper you pass over, but not at these. When you
read every title left and none matters, `--reviewed` needs no row.

When the question, scope, target or criteria change, the grades from before are in doubt,
and `show DIR regrade` lists them, the likeliest to change first. Grade every paper
listed, the same again if it holds, until two lists in a row move none in or out of the
survey. Then `init DIR --grades-hold` keeps the rest; give the flag at once when only the
wording changes. The order of `regrade` misses what a wider scope lets in: find it with
`--title WORDS`.

Once the frontier is empty, `dupes DIR` lists what is, or may be, one work. `merge DIR`
folds the certain ones. For each other group run whichever of its two commands fits.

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
  where the scope or a small survey asks for it, with how many papers that drops.

End with one question that "yes" can answer. When the human changes something, run `init`
first, as a grade counts for the question of its time, then `triage`, then `seed`, and go
on from the `next:` line.

## 4. Trace, and repeat

`trace DIR` follows the citations of the new papers of grade 4 and up: backward to the
foundations they share, forward to who built on them. Go back to step 3 until `status DIR`
says SATURATED and not what is missing.

- **Search again once nothing is left to trace**, for what no citation leads to, in words
  that no search had yet. One that aims at papers you have, or misses the topic, proves
  nothing. Do it sooner when many papers have no reference list, as `trace` then finds
  only who cites them.
- **Claim saturation only when `status` does**, after a second look at the core: judge by
  abstract what `show DIR hubs --top 150`, the papers the survey cites most, has on the
  question below grade 3.
- **Watch for drift**: a round whose new papers all belong to one sub-field that cites the
  topic but does not answer the question. Give none more than a 3, so `trace` leaves them
  alone; `--title WORDS` lists them.
- **Stop after 6 rounds that each bring many new 4s.** The question is too broad: narrow
  it with the human. Small rounds do not count.
- **A small survey stops sooner**: grade until a whole list brings no 5, run
  `set-aside DIR --early`, trace one round and do the same again. You may stop, too, when
  the steps in `status` bring few new papers, or fewer than 5 have grade 4 and up. Say
  beside the "not saturated" of the coverage why you stopped.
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

`note DIR ID ID` makes a note for each, and names a `brief DIR THREAD` for each reader:
start them all at once, as subagents, each with that output word for word. `--focus` adds
what matters most; a question in it needs a `--field` of `init DIR` too. What a reader
finds the survey to lack, bring in with `seed DIR --title TITLE`, and grade it.

**What the answer hangs on is read in depth, however late it turns up**: its abstract may
not tell the result that decides. So trace each new 4 or 5 (the `next:` line of
`status DIR`), and give a paper you rest a claim on a note and a reader before you write.

Once the core is read, with a `web-sources.md`, give out `brief DIR --web` again: it has
the papers' claims held against today's docs.

Done when `check-notes DIR` passes, which records what was read. If a reading changes the
question, go back to step 3.

## 6. Write SUMMARY.md

One coherent account of the field, which tells each paper once:

- **Reading list**, first: what the human should read, in order, from the four kinds
  of step 5. For each, why it matters, what to look for, its date, and whether to read it
  for idea, evidence or framing.
- **The field**: the answer in short, why it matters, the threads.
- **State of the art**, first a table: for each setting that matters what leads, by the
  notes, `web-sources.md` and recent abstracts, closed systems too, with result, baseline,
  setup, who measured it (its authors or others), date and link. Beneath, only what a
  table cannot say: what does not compare, which sources contradict each other, what
  practice uses. Without benchmarks: the best supported practice.
- **Core papers**: what the field builds on: claim, evidence and whether it held up.
- **New directions**: what several recent papers of the survey have in common, read in
  depth or not, though it may win nothing yet: what is new, what it could open, its
  support, above all from a second group, and what stands in its way. Say so when it rests
  on a single paper.
- **Open questions**: where papers disagree and what nobody has tried, best supported
  first, each with what would settle it.
- **Coverage**: the block that `status DIR --provenance` prints, and by name what has
  grade 4 and up but was not read in depth, what S2 lacks, and what the human changed.
  Keep what it says of where the map is.

Beneath that table, and in New directions and Open questions, write numbered lists
(`1. **Title.** body`), which the atlas shows as cards. Cite a note as `[@key]`, which the
coverage block makes a link, and all else as `[title](address)`; mark what is from the web,
with date and reliability, or from an abstract.

**A number travels with its strongest objection**, the one in its note, and with what
others measured, where anybody did. Before you write "only", "every" or "none", search the
survey for the exception.

**Have it checked before you go on**: give a fresh subagent the output of
`brief DIR --check`, and correct what it finds, in every section that repeats it.

## 7. Build the atlas and hand over

`atlas DIR` builds `atlas.html` and tells how to fill missing views. What only you can
write goes into `atlas.json`, from the summary, citing note keys (`note-find` finds one).
`atlas --help` shows its format. Go on when it says `standard views: all present`.

**Make the page an artifact without asking**, as it is and private to the human, and write
its link in the coverage of the summary. Do not when the coverage says that the map stays
on their computer, or when the session has no tool for artifacts: give the path of the
page instead. When the coverage has a link already, save the live page, see with
`atlas-diff DIR PAGE` that only what you meant changes, and update it at that link.

Share it with others, or put it anywhere else, only when asked. The page credits Semantic
Scholar, as anything made public from a survey must; abstracts keep their own licences.

Then give the human the answer in short and the link or path, and say how you graded, and how many
papers were never read even by title. Ask what they would correct. A correction goes into
the summary, the page and the artifact.
