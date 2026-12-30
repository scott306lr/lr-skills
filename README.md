# paper-survey

A Claude Code plugin that surveys a research field for you. It follows citations
until nothing new turns up, reads the core papers in depth, and hands you a ranked
reading list, a summary and an interactive map.

It is for a researcher who enters a field and wants to know what to read, and why.
A chat answer names the papers a model remembers. This builds the citation graph
from [Semantic Scholar](https://www.semanticscholar.org/), grades every paper by how much
it matters to your question, and tells you what it did not read.

![The map of a survey on speculative decoding: a timeline with a lane for each of five sub-topics, the citation links of one selected paper, and beside it that paper's grade, problem, findings and the papers it builds on](docs/atlas.png)

*The map of a survey on speculative decoding, which followed citations for two rounds and
read 13 papers in depth. It opens at the papers of grade 4 and 5, here 60 of 170. The
plain circles are papers that were graded and not read in depth.*

## Quickstart

You need Claude Code, Python 3.10 or newer, and macOS or Linux.

### 1. Install the plugin

```bash
claude plugin marketplace add scott306lr/paper-survey
claude plugin install paper-survey@paper-survey
```

To undo, run `claude plugin uninstall paper-survey@paper-survey`.

### 2. Set up your Semantic Scholar key

A survey sends far more requests than Semantic Scholar allows without a key. Keys
are free: [request one](https://www.semanticscholar.org/product/api#api-key-form)
and it comes by email. Then paste this into your terminal, and paste the key when
it asks:

```bash
{ mkdir -p ~/.config/s2 && chmod 700 ~/.config/s2
printf 'Paste your key, then press Enter: '; read -rs S2_KEY; echo
printf '%s\n' "$S2_KEY" > ~/.config/s2/api_key; unset S2_KEY; }
```

The key does not show as you paste it. It stays out of your shell history, and only
your account can read the file.

### 3. Start a survey

Inside Claude Code, in the folder where it should live:

```
/paper-survey:paper-survey how can speculative decoding stay fast at large batch sizes?
```

It tests your key first and says what is wrong if it does not work. The rest of this
page is detail.

## What happens in a survey

1. **Frame.** You agree on the question, the sub-topics that an answer has to cover, the
   scope, the years, what makes a paper matter to you, and the papers that must be in.
   Papers from other years stay out, but for those you name.
2. **Search and triage.** Claude searches the question and each sub-topic. One more
   search looks at every paper that has the key terms of the question in its title or
   abstract, and brings the 1000 most cited and the 1000 newest of them. Claude grades
   each paper from 1 to 5 by title and abstract. From 3 up it is in the survey. What is
   tied to it by citations, or reads like it, comes first in the list, and after enough
   papers in a row that matter little the rest may stay unread. The summary says how
   many.
   **Then you steer.** Claude shows the most important papers so far, how many each
   sub-topic has, the closest calls it left out and the searches it would add. Say yes,
   or change the question, the sub-topics, the criteria, the searches or any grade. It
   asks once more after the first round of citations and then runs to the end. For a
   survey without stops, say so when you start.
   When your question is about tools or practice, Claude also reads documentation, blogs
   and issue threads from the start, for what no paper says, and to see that no paper
   they rely on is missing.
3. **Follow citations**, in both directions, from the papers of grade 4 and 5. Steps 2
   and 3 repeat until neither citations nor new searches bring more of them. When a survey
   stops before that, the summary says so.
4. **Read in depth** the core papers, the state of the art, the new directions and
   whatever speaks against the rest. Readers, each with a sub-topic or a few small ones,
   take the full text and fill in a note for each paper. If the web was read, what the
   papers claim is then held against today's documentation.
5. **Summarize.** You get the reading list, a table of the state of the art in each
   setting, with who measured it and what speaks against it, the core papers, the new
   directions that need not win yet, open questions, what stayed unread, and up to which day
   the survey looked for new work. Another Claude, which did not write it, checks the state
   of the art and the new directions against the notes and the papers before you get it.
6. **Map**, if you want one: a web page with every paper of the survey, on a timeline
   per sub-topic and in a ranked list, with the citation links, the research groups and
   what the web says. Cut it to the papers that matter most, or show them all.

Weeks later you can ask Claude to bring the survey up to date. The search for the key terms,
made again, brings what is new since, and only that has to be read.

Claude gives the grades, and you correct them on the way and at the end. They rest on
abstracts for most papers, so read the ones that matter to you yourself.

## What you get

Each survey is one folder of plain files:

| File | Holds |
|---|---|
| `SUMMARY.md` | the reading list, the state of the art, the core papers and the new directions |
| `notes/` | one note per paper read in depth |
| `web-sources.md` | what the web says, each source with its link, date and reliability, when your question is about tools or practice |
| `atlas.html`, `atlas.json` | the interactive map, in a single file, and the texts written for it |
| `papers.jsonl`, `edges.jsonl` | every paper seen, with its grade, and who cites whom |
| `meta.json` | the question, the scope, the years, your criteria, the sub-topics and the search history |
| `.cache/` | answers from Semantic Scholar, Crossref and arXiv, so nothing is asked twice but what may be new, the lists that Claude saw, and grades that wait for a mistake to be mended |

## Your key

- `S2_API_KEY` in the environment is used before the file. Start Claude Code from a
  shell that has it.
- To replace the key, run the commands of step 2 again. To remove it, delete
  `~/.config/s2/api_key`.
- The key is sent only to `api.semanticscholar.org`. It is never written into the
  survey folder.
- A new key allows one request per second. All surveys on your machine share that
  pace, so a large one takes a while. An interrupted search or trace goes on where it
  stopped.

| It says | Do this |
|---|---|
| no S2 API key | do step 2, or check that Claude Code sees `S2_API_KEY` |
| the key contains characters that no key has, or has length N | paste it again: something else came along with it, or part of it is missing |
| S2 rejected the API key (403) | the key was mistyped or is no longer valid: paste it again or request a new one |
| rate-limited, or server error | wait; it slows down and tries again by itself |
| did not answer in 8 tries, and it is busy | your key is fine: run the same again later, and it goes on from what was done |
| did not answer in 8 tries, the last one a network error | see whether you are online, then run the same again |

## What it touches

- It reads from Semantic Scholar and arXiv, from [Crossref](https://www.crossref.org/),
  which has many reference lists that publishers withhold from Semantic Scholar, and from
  GitHub and Hugging Face to check code links. Crossref gets the DOIs of the papers and the
  name of this plugin. For GitHub it uses `GITHUB_TOKEN` or your `gh` login to github.com
  if there is one.
- Claude reads papers in full on arXiv or its mirror ar5iv. When your question is
  about tools or practice, it also reads documentation, blogs and forums on the web.
- The map loads its fonts from Google each time it is opened.
- It writes to the survey folder, and two small files in `~/.cache/s2` and
  `~/.cache/crossref` that keep the pace.
- Nothing is published unless you ask to share it. If you share a survey, credit Semantic
  Scholar, as [its license](https://www.semanticscholar.org/product/api/license)
  requires. The map does so by itself. It also holds the abstracts of its papers, which
  keep licences of their own, so mind that when you share it.

## License

[MIT](LICENSE)
