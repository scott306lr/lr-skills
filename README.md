# lr-skills

Skills for [Claude Code](https://claude.com/claude-code). Each is a plugin of its own, so
take only what you want.

| Plugin | What it does |
| --- | --- |
| [`paper-survey`](plugins/paper-survey/README.md) | Surveys a research field: the core papers, the state of the art, new directions, and a map |
| [`next`](plugins/next/README.md) | Moves a repo's plan forward: Claude hands tasks to builders, and a local gate decides what merges |
| [`prior-art`](plugins/prior-art/README.md) | Looks up how widely used systems solve a design problem, before you build your own |

## Install

```bash
claude plugin marketplace add scott306lr/lr-skills
claude plugin install paper-survey@lr-skills
claude plugin install next@lr-skills
claude plugin install prior-art@lr-skills
```

## License

[MIT](LICENSE)
