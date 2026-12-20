# Component README template

Every `components/<name>/README.md` uses exactly these sections, in this order, so an agent can
find things without reading everything. Keep sentences short; commands must be copy-pasteable.

```markdown
# <Component name>

> One sentence: what this gives the Hermes setup.

## Why
Problem it solves and the decision behind it (with the measured numbers, if any).

## Depends on
Other components (by folder name) and host requirements (GPU, RAM, ports).

## Files
| Repo path | Install to | Notes |
|---|---|---|

## Install
Numbered steps with exact commands. Use `$HOME` and `<PLACEHOLDERS>` (docs/placeholders.md).

## Configuration
Settings worth changing. Secrets by NAME only, with where they live (`.env.example` lists them).

## Verify
Commands and the output that means "works".

## Rollback
How to switch it off or go back to the previous state.

## Gotchas
Things learned the hard way (one bullet each, with the symptom).
```
