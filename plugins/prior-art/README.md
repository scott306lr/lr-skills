# prior-art

A Claude Code skill that looks up how others solved a design problem before you solve it
again. You get

- the convention, and the systems that chose otherwise, with their reasons
- approaches that were tried and dropped
- what your plan lacks, and what it has that others do not

Claims about code link to the lines at a fixed commit. Each repository comes with its stars,
last push and whether it is maintained. Claude opens the sources itself, but check the ones
that your decision rests on.

## Install

You need Claude Code. With the [GitHub CLI](https://cli.github.com/) logged in, Claude can
also read code and repository data through `gh`.

```bash
claude plugin marketplace add scott306lr/lr-skills
claude plugin install prior-art@lr-skills
```

## Use

Claude uses it by itself when a design is open. To ask for it:

```
/prior-art:prior-art how do processes on one machine share a rate limit without a server?
```

A survey takes some minutes and many web requests. A long one runs in a subagent. Both count
towards your Claude usage.

## License

[MIT](https://github.com/scott306lr/lr-skills/blob/main/LICENSE)
