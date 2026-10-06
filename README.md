# awsk

Get AWS IAM Identity Center (SSO) credentials into your fish shell by account and role, and keep favorites for the ones you use every day.

It covers the same ground as `aws-sso eval` and `aws-sso exec` from [aws-sso-cli](https://github.com/synfinatic/aws-sso-cli), but it sits on the plain AWS CLI. It reads your existing `[sso-session]` from `~/.aws/config` and uses the token that `aws sso login` already caches, so there is no second login or credential store.

```
awsk                             pick an account and role with fzf, export keys into this shell
awsk prod                        favorite "prod", or a search: one match exports, several open fzf
awsk prod us-west-2              the same, in another region
awsk exec prod -- terraform plan run one command with the keys, leave the shell alone
awsk profile prod [--name p]     write [profile prod] to ~/.aws/config as an SSO profile
awsk fav                         list favorites
awsk fav add prod acme-prod admin  save a favorite (fzf if the query matches several roles)
awsk fav rm prod                 remove it
awsk refresh [--session NAME]    reload accounts and roles from SSO
awsk who                         account, role, and minutes left in this shell
awsk clear                       remove the keys from this shell
```

A query is a favorite name or any words from the account name, account ID, alias, or role. Every word has to match. Tab completes subcommands and favorite names.

## Requirements

- fish 3.5 or later
- Python 3.9 or later (the one that ships with macOS is fine), standard library only
- AWS CLI v2 with an `[sso-session]` in `~/.aws/config`. If you don't have one, run `aws configure sso`.
- [fzf](https://github.com/junegunn/fzf) for the picker. Without it, a query has to match exactly one role.

## Install

```sh
git clone https://github.com/adamsimp/awsk.git
cd awsk
./install.sh              # symlinks the function and completions into ~/.config/fish
./install.sh --uninstall  # removes them
```

The first time you run `awsk`, it loads your accounts and roles from SSO. If your login has expired, it runs `aws sso login` first. Run `awsk refresh` again whenever you gain access to new accounts or roles.

If `~/.aws/config` has more than one sso-session, choose one with `awsk refresh --session NAME`. awsk remembers the choice.

## Config

awsk keeps its state in `~/.config/awsk/config.json` (or `$XDG_CONFIG_HOME/awsk`, or `$AWSK_CONFIG_DIR`):

```json
{
  "sso_session": "acme",
  "default_region": "us-east-1",
  "favorites": {
    "prod": {"account": "123456789012", "role": "AdministratorAccess", "region": "us-east-1"}
  },
  "accounts": [
    {"name": "acme-prod", "id": "123456789012", "roles": ["AdministratorAccess", "ReadOnlyAccess"], "aliases": ["prod"]}
  ]
}
```

`awsk refresh` rewrites `accounts` and keeps `favorites` and each account's `aliases`. Aliases are extra search words you can add by hand. A favorite's `region` is optional. Without one, awsk uses `default_region`, then the `region` in your `[default]` profile, then `us-east-1`.

## What it sets

`awsk` and `awsk exec` set `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `AWS_CREDENTIAL_EXPIRATION`, `AWS_REGION`, and `AWS_DEFAULT_REGION`. They also set `AWSK_ACCOUNT` and `AWSK_ROLE`, which `awsk who` reads and which you can show in a prompt. `AWS_PROFILE` is unset so a leftover profile can't win over the new keys.

`awsk profile` writes an SSO profile (`sso_session`, `sso_account_id`, `sso_role_name`, `region`), not static keys, so the AWS CLI and SDKs renew it on their own. It replaces only its own `[profile NAME]` section and leaves the rest of the file as it was.

## How it works

`awsk.py` does the work. For `awsk` and `awsk clear`, it prints fish `set` commands, and the fish function sources them, since a child process can't change its parent shell's variables. If anything fails, it prints nothing to stdout and your shell stays as it was. Other subcommands run the script directly.

Keys come from `aws sso get-role-credentials`. Any process can read command line arguments with `ps`, so awsk never passes the SSO token as one. It writes the request to a temporary file with mode 0600, passes it with `--cli-input-json`, and deletes the file when the call returns.

## Development

```sh
python3 -m unittest discover -s tests -v
```

The tests run `awsk.py` and the fish function against stub `aws` and `fzf` commands in `tests/fakebin`, with a throwaway `HOME` and config, so they make no network calls. CI runs them on macOS and Ubuntu.

## License

MIT
