#!/usr/bin/env python3
"""awsk: AWS IAM Identity Center (SSO) keys for the shell, with favorites.

Python 3.9+, standard library only. Accounts and favorites live in
~/.config/awsk/config.json. The portal comes from an [sso-session] section in
~/.aws/config, and keys come from `aws sso get-role-credentials` using the
token that `aws sso login` caches in ~/.aws/sso/cache.

The fish wrapper sources the stdout of `export` and `clear`, so those two
print shell code and nothing else. Every message goes to stderr.
"""
import configparser
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

CONFIG_DIR = os.path.expanduser(
    os.environ.get("AWSK_CONFIG_DIR")
    or os.path.join(os.environ.get("XDG_CONFIG_HOME") or "~/.config", "awsk"))
CONFIG = os.path.join(CONFIG_DIR, "config.json")
REGION_RE = re.compile(r"^[a-z]{2}(-gov)?-[a-z]+-\d$")
VARS = ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_CREDENTIAL_EXPIRATION",
        "AWS_REGION", "AWS_DEFAULT_REGION", "AWSK_ACCOUNT", "AWSK_ROLE"]

USAGE = """\
awsk [query...]                  export keys into this shell (fzf picker if several match)
awsk exec [query...] -- cmd ...  run one command with the keys
awsk profile [query...] [--name N]  write an SSO profile to ~/.aws/config
awsk fav                         list favorites
awsk fav add NAME [query...]     save a favorite; awsk fav rm NAME removes it
awsk refresh [--session NAME]    reload accounts and roles from SSO
awsk who                         keys in this shell and time left
awsk clear                       remove the keys from this shell

A query is a favorite name or words matched against account name, ID, alias,
and role. Add a region (us-west-2) to override the region."""

# Homebrew's bin folders are appended so aws and fzf are found from minimal
# environments, while a PATH set by the caller still wins.
os.environ["PATH"] = ":".join([p for p in os.environ.get("PATH", "").split(":") if p] +
                              ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"])


class Fail(Exception):
    pass


def say(msg):
    print(f"awsk: {msg}", file=sys.stderr)


# ---------------------------------------------------------------- config

def load_cfg():
    try:
        with open(CONFIG) as f:
            cfg = json.load(f)
    except FileNotFoundError:
        cfg = {}
    cfg.setdefault("accounts", [])
    cfg.setdefault("favorites", {})
    return cfg


def save_cfg(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = CONFIG + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    os.replace(tmp, CONFIG)


def aws_config_path():
    return os.path.expanduser(os.environ.get("AWS_CONFIG_FILE") or "~/.aws/config")


def read_aws_config():
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(aws_config_path())
    return parser


def session(cfg, name=None):
    """Return (name, start_url, sso_region) for the sso-session to use."""
    path = aws_config_path()
    parser = read_aws_config()
    found = {s[len("sso-session "):].strip(): parser[s] for s in parser.sections()
             if s.startswith("sso-session ")}
    name = name or cfg.get("sso_session")
    if not name:
        if not found:
            raise Fail(f"no [sso-session] in {path}. Run `aws configure sso` first.")
        if len(found) > 1:
            raise Fail(f"{path} has several sso-sessions: {', '.join(sorted(found))}. "
                       "Pick one with `awsk refresh --session NAME`.")
        name = next(iter(found))
    if name not in found:
        raise Fail(f"no [sso-session {name}] in {path}")
    sec = found[name]
    if not sec.get("sso_start_url"):
        raise Fail(f"[sso-session {name}] in {path} has no sso_start_url")
    return name, sec["sso_start_url"], sec.get("sso_region", "us-east-1")


def default_region(cfg):
    parser = read_aws_config()
    fallback = parser["default"].get("region") if parser.has_section("default") else None
    return cfg.get("default_region") or fallback or "us-east-1"


def with_accounts():
    """Load the config, running a refresh first if there is no account list yet."""
    cfg = load_cfg()
    if not cfg["accounts"]:
        say("no account list yet, running awsk refresh")
        refresh(cfg)
    return cfg


def targets(cfg):
    """Every account and role pair as a dict, favorites first."""
    by_id = {str(a.get("id")): a for a in cfg["accounts"]}
    out = []
    for fav, f in sorted(cfg["favorites"].items()):
        acct = by_id.get(str(f.get("account")), {})
        out.append({"fav": fav, "id": str(f.get("account")), "name": acct.get("name", str(f.get("account"))),
                    "role": f.get("role", ""), "region": f.get("region"),
                    "aliases": acct.get("aliases", [])})
    for a in cfg["accounts"]:
        for role in a.get("roles") or []:
            out.append({"fav": None, "id": str(a.get("id")), "name": a.get("name", ""), "role": role,
                        "region": None, "aliases": a.get("aliases", [])})
    return out


def label(t):
    return f"{t['name']} / {t['role']}"


def resolve(cfg, words):
    """Pick one target from the query words. Returns (target, region or None)."""
    region = None
    rest = []
    for w in words:
        if REGION_RE.match(w.lower()):
            region = w.lower()
        else:
            rest.append(w)
    all_t = targets(cfg)
    if len(rest) == 1:
        exact = [t for t in all_t if t["fav"] == rest[0]]
        if exact:
            return exact[0], region
    needle = " ".join(rest).lower().split()
    hits = []
    for t in all_t:
        hay = " ".join([t["fav"] or "", t["name"], t["id"], t["role"], *t["aliases"]]).lower()
        if all(w in hay for w in needle):
            hits.append(t)
    if not hits:
        raise Fail(f"no account or favorite matches '{' '.join(rest)}'")
    if len(hits) == 1:
        return hits[0], region
    return pick(hits, " ".join(rest)), region


def pick(hits, query):
    lines = [f"{i}\t{'★ ' + t['fav'] if t['fav'] else ' '}\t{t['name']}\t{t['role']}\t{t['id']}"
             for i, t in enumerate(hits)]
    try:
        r = subprocess.run(["fzf", "--delimiter", "\t", "--with-nth", "2..", "--height", "40%",
                            "--reverse", "--prompt", "aws> "],
                           input="\n".join(lines), stdout=subprocess.PIPE, text=True)
    except FileNotFoundError:
        raise Fail(f"'{query}' matches {len(hits)} roles and fzf is not installed: "
                   + ", ".join(label(t) for t in hits[:8]))
    if r.returncode != 0 or not r.stdout.strip():
        raise Fail("cancelled")
    return hits[int(r.stdout.split("\t", 1)[0])]


# ---------------------------------------------------------------- SSO

def norm(url):
    return url.split("#")[0].rstrip("/").lower()


def parse_ts(s):
    s = s.replace("UTC", "+00:00").replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def find_token(start_url):
    best = None
    for path in glob.glob(os.path.expanduser("~/.aws/sso/cache/*.json")):
        try:
            with open(path) as f:
                d = json.load(f)
        except Exception:  # noqa: BLE001
            continue
        if "accessToken" not in d or norm(d.get("startUrl", "")) != norm(start_url):
            continue
        exp = parse_ts(d.get("expiresAt", ""))
        if exp <= datetime.now(timezone.utc):
            continue
        if best is None or exp > best[0]:
            best = (exp, d)
    return best[1] if best else None


def token(cfg, name=None):
    """Return (access token, SSO region), running `aws sso login` if needed."""
    name, start_url, sso_region = session(cfg, name)
    tok = find_token(start_url)
    if not tok:
        say("no valid SSO token, running aws sso login")
        # The login's own output goes to stderr, since stdout may be sourced.
        if subprocess.run(["aws", "sso", "login", "--sso-session", name], stdout=sys.stderr).returncode != 0:
            raise Fail("aws sso login failed")
        tok = find_token(start_url)
        if not tok:
            raise Fail(f"still no token for {start_url} after login")
    return tok["accessToken"], tok.get("region") or sso_region


def sso_call(op, params, region):
    """Run `aws sso <op>`, passing params (token included) in a private file.

    Any process can read command line arguments through ps, so the token goes
    through --cli-input-json. The CLI will not read that from a pipe, so it is
    a file created with mode 0600 and deleted when the call returns.
    """
    fd, path = tempfile.mkstemp(prefix="awsk-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(params, f)
        r = subprocess.run(["aws", "sso", op, "--cli-input-json", f"file://{path}", "--region", region,
                            "--output", "json"], capture_output=True, text=True)
    finally:
        os.unlink(path)
    if r.returncode != 0:
        raise Fail(r.stderr.strip() or f"aws sso {op} failed")
    return json.loads(r.stdout)


def refresh(cfg, name=None):
    name = session(cfg, name)[0]
    tok, region = token(cfg, name)
    accounts = sso_call("list-accounts", {"accessToken": tok}, region).get("accountList", [])
    accounts.sort(key=lambda a: a.get("accountName", "").lower())

    def roles_for(a):
        return sso_call("list-account-roles", {"accessToken": tok, "accountId": a["accountId"]},
                        region).get("roleList", [])

    # One call per account, run side by side so large organizations stay quick.
    with ThreadPoolExecutor(max_workers=8) as pool:
        all_roles = list(pool.map(roles_for, accounts))
    old = {str(a.get("id")): a for a in cfg["accounts"]}
    cfg["sso_session"] = name
    cfg["accounts"] = [{
        "name": a.get("accountName", a["accountId"]),
        "id": a["accountId"],
        "roles": sorted(r["roleName"] for r in roles),
        "aliases": old.get(a["accountId"], {}).get("aliases", []),
    } for a, roles in zip(accounts, all_roles)]
    save_cfg(cfg)
    say(f"loaded {len(cfg['accounts'])} accounts from sso-session {name}")


def credentials(cfg, t, region):
    tok, sso_region = token(cfg)
    c = sso_call("get-role-credentials", {"accessToken": tok, "accountId": t["id"], "roleName": t["role"]},
                 sso_region)["roleCredentials"]
    exp = datetime.fromtimestamp(c["expiration"] / 1000, timezone.utc)
    region = region or t["region"] or default_region(cfg)
    say(f"{label(t)} ({region}), expires {exp.astimezone():%H:%M}")
    return {
        "AWS_ACCESS_KEY_ID": c["accessKeyId"],
        "AWS_SECRET_ACCESS_KEY": c["secretAccessKey"],
        "AWS_SESSION_TOKEN": c["sessionToken"],
        "AWS_CREDENTIAL_EXPIRATION": exp.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "AWS_REGION": region,
        "AWS_DEFAULT_REGION": region,
        "AWSK_ACCOUNT": t["name"],
        "AWSK_ROLE": t["role"],
    }


def fish_quote(v):
    return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"


# ---------------------------------------------------------------- commands

def cmd_export(args):
    cfg = with_accounts()
    t, region = resolve(cfg, args)
    env = credentials(cfg, t, region)
    sys.stdout.write("".join(f"set -gx {k} {fish_quote(v)}\n" for k, v in env.items()) + "set -e AWS_PROFILE\n")


def cmd_clear(_args):
    sys.stdout.write("".join(f"set -e {v}\n" for v in VARS))


def cmd_exec(args):
    if "--" not in args:
        raise Fail("usage: awsk exec [query...] -- command [args...]")
    i = args.index("--")
    query, cmd = args[:i], args[i + 1:]
    if not cmd:
        raise Fail("no command after --")
    cfg = with_accounts()
    t, region = resolve(cfg, query)
    env = dict(os.environ)
    env.pop("AWS_PROFILE", None)
    env.update(credentials(cfg, t, region))
    try:
        os.execvpe(cmd[0], cmd, env)
    except FileNotFoundError:
        raise Fail(f"command not found: {cmd[0]}")


def take_option(args, flag):
    """Remove `flag VALUE` from args and return (value or None, remaining args)."""
    if flag not in args:
        return None, args
    i = args.index(flag)
    if i + 1 >= len(args):
        raise Fail(f"{flag} needs a value")
    return args[i + 1], args[:i] + args[i + 2:]


def cmd_profile(args):
    name, args = take_option(args, "--name")
    cfg = with_accounts()
    t, region = resolve(cfg, args)
    name = name or t["fav"] or re.sub(r"[^a-z0-9-]+", "-", label(t).lower()).strip("-")
    body = [f"sso_session = {session(cfg)[0]}", f"sso_account_id = {t['id']}",
            f"sso_role_name = {t['role']}", f"region = {region or t['region'] or default_region(cfg)}"]
    path = aws_config_path()
    action = write_section(path, f"[profile {name}]", body)
    say(f"{action} [profile {name}] in {path} ({label(t)}). Use: aws --profile {name} ...")


def write_section(path, header, body):
    """Replace or append one INI section and leave every other line alone."""
    try:
        with open(path) as f:
            old = f.read().splitlines()
    except FileNotFoundError:
        old = []
    new = [header, *body]
    out, i, found = [], 0, False
    while i < len(old):
        if old[i].strip() == header:
            found = True
            i += 1
            while i < len(old) and not old[i].lstrip().startswith("["):
                i += 1
            out += new + [""]
            continue
        out.append(old[i])
        i += 1
    if not found:
        if out and out[-1].strip():
            out.append("")
        out += new
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".awsk.tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(out).rstrip("\n") + "\n")
    os.replace(tmp, path)
    return "updated" if found else "added"


def cmd_fav(args):
    if not args:
        cfg = load_cfg()
        if not cfg["favorites"]:
            say("no favorites yet. Add one with: awsk fav add NAME [query...]")
        for t in targets(cfg):
            if t["fav"]:
                print(f"{t['fav']:<12} {label(t)}  {t['id']}" + (f"  {t['region']}" if t["region"] else ""))
        return
    if args[0] == "add" and len(args) >= 2:
        cfg = with_accounts()
        name = args[1]
        t, region = resolve(cfg, args[2:])
        cfg["favorites"][name] = {"account": t["id"], "role": t["role"]}
        if region or t["region"]:
            cfg["favorites"][name]["region"] = region or t["region"]
        save_cfg(cfg)
        say(f"favorite {name}: {label(t)}")
    elif args[0] == "rm" and len(args) == 2:
        cfg = load_cfg()
        if cfg["favorites"].pop(args[1], None) is None:
            raise Fail(f"no favorite named {args[1]}")
        save_cfg(cfg)
        say(f"removed favorite {args[1]}")
    else:
        raise Fail("usage: awsk fav [add NAME [query...] | rm NAME]")


def cmd_favs(_args):
    """Completion helper: one `name<TAB>description` line per favorite."""
    cfg = load_cfg()
    for t in targets(cfg):
        if t["fav"]:
            print(f"{t['fav']}\t{label(t)}")


def cmd_refresh(args):
    name, args = take_option(args, "--session")
    if args:
        raise Fail("usage: awsk refresh [--session NAME]")
    refresh(load_cfg(), name)


def cmd_who(_args):
    acct = os.environ.get("AWSK_ACCOUNT")
    if not acct or not os.environ.get("AWS_ACCESS_KEY_ID"):
        raise Fail("no awsk keys in this shell")
    exp = parse_ts(os.environ.get("AWS_CREDENTIAL_EXPIRATION", ""))
    mins = int((exp - datetime.now(timezone.utc)).total_seconds() // 60)
    left = f"{mins} min left" if mins > 0 else "expired"
    print(f"{acct} / {os.environ.get('AWSK_ROLE', '?')} ({os.environ.get('AWS_REGION', '?')}), {left}")


def cmd_help(_args):
    print(USAGE)


COMMANDS = {"export": cmd_export, "clear": cmd_clear, "exec": cmd_exec, "profile": cmd_profile,
            "fav": cmd_fav, "_favs": cmd_favs, "refresh": cmd_refresh, "who": cmd_who,
            "help": cmd_help, "-h": cmd_help, "--help": cmd_help}


def main(argv):
    cmd = argv[0] if argv else "help"
    if cmd not in COMMANDS:
        say(f"unknown command {cmd}")
        return 2
    try:
        COMMANDS[cmd](argv[1:])
    except Fail as e:
        say(str(e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
