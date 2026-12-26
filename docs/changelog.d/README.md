# Changelog fragments

Each pull request with a user- or operator-visible change adds one new file here
instead of editing [CHANGELOG.md](../CHANGELOG.md). Two open pull requests then never
conflict over the changelog, whichever merges first.

## One fragment

- Name: `<issue>-<short-slug>.md`, for example `344-changelog-fragments.md`. Two pull
  requests for one issue use different slugs.
- First line: the section, exactly `Added`, `Changed` or `Fixed`.
- Then one Markdown bullet with the entry, wrapped as in the changelog and ending with
  `Refs #<issue>.`
- Never edit or rename another pull request's fragment. Correct your own in a follow-up.

```markdown
Changed
- Keep changelog entries as one file per change. Refs #344.
```

## At release

Move every fragment's bullet under its section in a new version heading of
[CHANGELOG.md](../CHANGELOG.md), then delete the fragments in the same commit.
This README stays.
