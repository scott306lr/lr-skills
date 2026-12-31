# What clean means here

The one standard for this repo. Builders work by it and the reviewer judges by
it. It draws on *A Philosophy of Software Design* (Ousterhout), *Unit Testing*
(Khorikov) and *Working Effectively with Legacy Code* (Feathers).

**The aim: the next change is easy, even if the goal is different.**

## Making a change

1. **Look** at the change and whatever it depends on, as widely as needed.
2. **Pin** with tests any behavior you will touch that has none.
3. **Prepare.** If the design does not fit the change, fix the design first. For
   a new or changed interface, sketch two different designs and pick one. Put
   the rejected one, and why, in the commit message.
4. **Change** it, with tests.
5. **Redesign** as if it had always been there. Delete what it replaced.

Commit pinning, refactoring and new behavior separately, so each can be checked
and undone alone.

## Design

- Complexity is the enemy. Its signs: one change needs edits in many places, a
  reader must hold too much in mind, or it is unclear what else must change.
- Modules are deep: a small interface that hides a lot. Splitting code into
  many thin pieces is not cleaning it.
- Each decision that may change lives in one place. If two modules must change
  together, they share something that belongs in one of them.
- Interfaces are a little more general than today's use, never built for
  imagined ones.
- Look for edge cases and ways to misuse an interface, and refine it until they
  cannot arise. A guard, option, message or paragraph for each is the last resort.
- Everything needed to work on the code is in the code and tests. What must stay
  true is a test. A comment or docstring says only what neither can show: what an
  interface promises, or a cause outside the repo, with a link. What was tried and
  rejected is in the commit message.
- Reread each new or changed comment and docstring in the finished file, without the
  diff. It says what is, not what was: delete it if it repeats the code, tells history,
  or depends on knowing what changed. If it excuses a workaround, fix the code.
- Prose is a cost too. A doc or comment is not a requirement: challenge it, and
  delete what is stale, repeated, or explains a case that a better design would not
  have. If an interface takes long to explain, change the interface.

## Tests

- Test behavior a caller can see, through the interface. A test should fail for
  a real bug and survive a refactor.
- Keep decisions apart from I/O, time and randomness. Test the decisions
  directly, and cover the thin outer layer with a few integration tests.
- Fake only what is outside our control, behind an adapter we own. Faking
  our own modules ties tests to structure, so they break on refactors.
- Needing a sleep, a patch or a private member in a test means the design needs
  fixing, not the test.
- Delete tests that cost more than they catch.
- For numerical and research code, check against known reference results within
  a stated tolerance.

## Code without tests

- Pin what it does now with tests before changing or cleaning it, even if that
  behavior looks wrong. Report the wrong behavior; do not quietly fix it.
- Make only the smallest, safest edits needed to get those tests in place.
- Then refactor, and replace the pinning tests with proper ones.

## When these pull apart

1. Safety first: untested code gets pinned before it gets better.
2. A deep module beats short functions.
3. An awkward step is fine inside a ticket, never at the end of one.
