# Contributing

Thanks for helping. Reports from real networks are the most useful thing you can send.

## Reporting a bug or an idea

[Open an issue](https://github.com/molehome/ha-TelltaleDNS/issues/new/choose). For a bug, attach the diagnostics file (**⋮ → Download diagnostics** on the integration): it has no names, addresses, domains or token in it. Never post your API token. Security problems go through [SECURITY.md](SECURITY.md) instead.

Problems with TelltaleDNS itself belong in [its own repository](https://github.com/paimonsoror/telltaledns/issues).

## Changing the code

Send a pull request. [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) has how the code is laid out, what to keep and how to run the tests. Update the docs in the same pull request. What is planned for later is in [docs/BACKLOG.md](docs/BACKLOG.md).

## Credit

Reports and ideas count as much as code. Anyone who sends a useful bug report, idea, test, document or change can be thanked in the README's Contributors table, which follows the
[All Contributors](https://github.com/all-contributors/all-contributors) specification. Nobody is listed yet, so the table isn't there. Being listed gives no access to the repository. Would you rather not be listed, or under another name? Say so in your issue or pull request, at any time.

The maintainer decides who is added, and for what. The list is `.all-contributorsrc`. Don't edit the table by hand: with Node 22.22 or later, run this and send both files in a pull request.

```bash
npx @all-contributors/cli@7.2.2 add THEIR-GITHUB-NAME bug,ideas
```

The [emoji key](https://allcontributors.org/en/project/specification/emoji-key) has the words to use.

**The first person to be added:** put this in `README.md`, above the licence, before running the command.

```markdown
## Contributors

Thank you to everyone who has helped:

<!-- ALL-CONTRIBUTORS-LIST:START - Do not remove or modify this section -->
<!-- ALL-CONTRIBUTORS-LIST:END -->
```
