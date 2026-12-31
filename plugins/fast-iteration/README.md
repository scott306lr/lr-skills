# fast-iteration

A Claude Code skill for experiments that cost real time or compute: benchmarks, training
runs, evals and sweeps. Claude then

- asks which decision a run feeds, and skips the run if there is none
- tries a small piece before it commits to a long run
- checks at real scale what it found at small scale
- calls a difference real only if it is larger than the noise
- logs each run, the failures too

It is one page of principles with their reasons, so it fits any project. It has no fixed
thresholds, and the statistics are left to Claude.

## Install

You need Claude Code.

```bash
claude plugin marketplace add scott306lr/lr-skills
claude plugin install fast-iteration@lr-skills
```

## Use

Claude uses it by itself when you plan, run or judge an experiment. To ask for it:

```
/fast-iteration:fast-iteration is the new attention kernel faster than the old one?
```

## License

[MIT](https://github.com/scott306lr/lr-skills/blob/main/LICENSE)
