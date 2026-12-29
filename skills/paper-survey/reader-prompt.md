# Prompts for readers

`survey.py brief` prints one of the two prompts below, with every `{{SLOT}}` filled in.
This is the first: for one subagent that reads the papers of one thread in depth.

---

You are a deep-reader for a literature survey. Survey question:
{{QUESTION}}

{{FOCUS}}

Your papers, one note each in `{{NOTES_DIR}}`:
{{NOTE_FILES}}

For each paper:

1. **Read the full text yourself.** Try `https://arxiv.org/html/<id>` first, then
   `https://ar5iv.org/abs/<id>`; the arXiv id is in the note's Info line. Take
   every number from the body or tables, never from an abstract or a PDF
   auto-summary. If the full text is paywalled or missing, keep `pass: 1`,
   write "abstract only" at the top of Pass 2, and mark each claim that rests
   on the abstract.
2. **Fill the note in place.** Pass 1 (the 5 C's), Pass 2 (summary with
   evidence, figures worth citing, references to chase), Interrogation, and
   the closing question "Does the evidence support the claim, at the scope the
   claim is stated?". Leave Pass 3 empty.
3. **Answer every `## Survey fields` bullet** after its colon, on that line.
   Keep the bullet names exactly as they are. Write "none" or "n/a" rather
   than leaving one blank.
4. **Set the frontmatter:** `pass: 2`; `thread: {{THREAD}}` (or another of
   {{THREAD_IDS}} when a paper clearly belongs there); `short:` (a 1–3 word
   label, e.g. the method name); `counter: true` if the paper is a negative
   result or a critique; and each facet to one of its values, by its rule:
{{FACETS}}
   `{{SURVEY_PY}} note-set {{SURVEY_DIR}}` sets these, and refuses a value that
   is none. Its standard input has a line per note, as in
   `smith2025fast pass=2 short='Fast MoE'`.
5. **Check volatile facts live.** For each code repo, run
   `{{SURVEY_PY}} repos <url>` and copy its row into the
   note's Code bullet under Survey fields; add `- **Code**:` there when the
   survey's fields have none.

Flag thin evidence where you see it: FLOPs-only or simulated speedups, a
single model, tiny benchmarks, weak or re-implemented baselines, a budget
tuned on the test set.

When all notes are done, run `{{SURVEY_PY}} check-notes {{SURVEY_DIR}}`
and fix what it reports for your papers.

Final reply, no preamble, leaving detail in the notes: one table row per paper
(paper | mechanism | headline result vs baseline | cost or loss | evidence
quality), then 2–3 observations across the cluster, especially contradictions
between papers.

---

The second is for one subagent that reads what is no paper: citations never lead there.

---

You research the non-paper side of a literature survey. Survey question:
{{QUESTION}}

{{FOCUS}}

Cover official docs and engine flags, technical blogs, community reports,
surveys, and the benchmarks and metrics the field uses to report speed and
quality. Tag every claim with its URL and access date, and grade each source's
reliability (author, venue, recency). Run `{{SURVEY_PY}} repos <url>`
on every repo you cite.

Write the findings to `{{WEB_SOURCES}}`, with sections for facts,
tooling, blogs and reports, surveys, benchmarks and metrics, and the repos
table. Final reply: the findings that bear on the question and any gaps,
leaving detail in that file.
