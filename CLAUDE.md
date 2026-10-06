# CLAUDE.md

Notes for coding agents working on awsk. Read README.md first.

## Rules

- Python 3.9+ standard library only. No pip dependencies. Test with the macOS system Python (`/usr/bin/python3`) as well as a current one.
- The fish function sources the stdout of `awsk.py export` and `awsk.py clear`. Those two commands print fish code and nothing else. Every message, including output from `aws sso login`, goes to stderr. A failed export must print nothing to stdout.
- Never put the SSO access token or role credentials on a command line. Calls to `aws sso` go through `sso_call()`, which passes the token in a 0600 temp file.
- `awsk profile` writes SSO profiles only. Never write static keys to `~/.aws/config` or `~/.aws/credentials`.
- Edits to `~/.aws/config` replace one `[profile NAME]` section and leave every other line untouched.
- Nothing real goes in the repo: no company names, start URLs, or account IDs. Use `example`/`acme` names and the AWS placeholder ID `123456789012`.
- Docs, help text, comments, and commit messages: plain sentences, no em or en dashes.

## Commands

```sh
python3 -m unittest discover -s tests -v
for f in fish/*/*.fish; do fish --no-execute "$f"; done
```

## Testing

`tests/test_awsk.py` runs `awsk.py` and the fish function as subprocesses with a throwaway `HOME`, `AWSK_CONFIG_DIR`, and `AWS_CONFIG_FILE`, and with the stub `aws` and `fzf` in `tests/fakebin` first on `PATH`. The `fzf` stub picks the first line. Set `AWS_STUB_LOG` to record the stub's arguments. Add a test for every behavior change. The real fzf picker and real SSO calls are not covered, so check those by hand.
