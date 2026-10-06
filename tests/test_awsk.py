"""Black box tests: run awsk.py, and the fish wrapper when fish is installed,
against the stub aws and fzf in tests/fakebin. No network.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKEBIN = os.path.join(ROOT, "tests", "fakebin")
START_URL = "https://example.awsapps.com/start"

SESSION = f"[sso-session example]\nsso_start_url = {START_URL}/\nsso_region = us-east-1\n"
ACCOUNTS = [
    {"name": "example-prod", "id": "123456789012", "roles": ["AdministratorAccess", "ReadOnlyAccess"],
     "aliases": ["prod"]},
    {"name": "example-media", "id": "222222222222", "roles": ["ReadOnlyAccess"], "aliases": []},
]
FAVORITES = {"media": {"account": "222222222222", "role": "ReadOnlyAccess", "region": "us-west-2"}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        home = os.path.join(self.tmp, "home")
        self.config_dir = os.path.join(self.tmp, "config")
        os.makedirs(os.path.join(home, ".aws"))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AWS", "AWSK", "XDG"))}
        self.env.update({
            "HOME": home,
            "AWSK_CONFIG_DIR": self.config_dir,
            "AWS_CONFIG_FILE": os.path.join(home, ".aws", "config"),
            "PATH": FAKEBIN + ":" + os.environ.get("PATH", ""),
        })
        self.write_aws_config(SESSION)
        self.write_cfg({"sso_session": "example", "default_region": "us-east-1",
                        "accounts": ACCOUNTS, "favorites": FAVORITES})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_aws_config(self, text):
        with open(self.env["AWS_CONFIG_FILE"], "w") as f:
            f.write(text)

    def aws_config(self):
        with open(self.env["AWS_CONFIG_FILE"]) as f:
            return f.read()

    def write_cfg(self, cfg):
        os.makedirs(self.config_dir, exist_ok=True)
        with open(os.path.join(self.config_dir, "config.json"), "w") as f:
            json.dump(cfg, f)

    def read_cfg(self):
        with open(os.path.join(self.config_dir, "config.json")) as f:
            return json.load(f)

    def login(self):
        cache = os.path.join(self.env["HOME"], ".aws", "sso", "cache")
        os.makedirs(cache, exist_ok=True)
        with open(os.path.join(cache, "t.json"), "w") as f:
            json.dump({"startUrl": START_URL + "/#", "region": "us-east-1",
                       "accessToken": "tok-secret", "expiresAt": "2099-01-01T00:00:00Z"}, f)

    def awsk(self, *args, check=True):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "awsk.py"), *args], env=self.env,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if check:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r


class Export(Base):
    def test_favorite_exports_fish_lines(self):
        self.login()
        out = self.awsk("export", "media").stdout
        self.assertIn("set -gx AWS_ACCESS_KEY_ID 'AKIAFAKE'", out)
        self.assertIn("set -gx AWS_SECRET_ACCESS_KEY 'sec\\'ret'", out)
        self.assertIn("set -gx AWS_SESSION_TOKEN 'tok'", out)
        self.assertIn("set -gx AWS_REGION 'us-west-2'", out)
        self.assertIn("set -gx AWS_CREDENTIAL_EXPIRATION '2100-01-01T00:00:00Z'", out)
        self.assertIn("set -gx AWSK_ACCOUNT 'example-media'", out)
        self.assertIn("set -e AWS_PROFILE", out)

    def test_search_with_one_match_and_region_override(self):
        self.login()
        out = self.awsk("export", "prod", "readonly", "eu-west-1").stdout
        self.assertIn("set -gx AWSK_ROLE 'ReadOnlyAccess'", out)
        self.assertIn("set -gx AWS_REGION 'eu-west-1'", out)

    def test_several_matches_open_picker_favorites_first(self):
        self.login()
        out = self.awsk("export").stdout  # the fzf stub picks the first line
        self.assertIn("set -gx AWSK_ACCOUNT 'example-media'", out)

    def test_no_match_fails_without_stdout(self):
        self.login()
        r = self.awsk("export", "nothing-like-this", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        self.assertIn("no account", r.stderr)

    def test_missing_token_logs_in_and_keeps_stdout_clean(self):
        r = self.awsk("export", "media")
        self.assertNotIn("Successfully", r.stdout)
        self.assertIn("set -gx AWS_ACCESS_KEY_ID", r.stdout)

    def test_clear_unsets_everything(self):
        out = self.awsk("clear").stdout
        for var in ("AWS_ACCESS_KEY_ID", "AWS_SESSION_TOKEN", "AWSK_ACCOUNT", "AWS_REGION"):
            self.assertIn(f"set -e {var}", out)


class Exec(Base):
    def test_runs_command_with_keys(self):
        self.login()
        r = self.awsk("exec", "media", "--", "sh", "-c", 'echo "$AWS_ACCESS_KEY_ID $AWS_REGION"')
        self.assertEqual(r.stdout.strip(), "AKIAFAKE us-west-2")

    def test_exit_code_passes_through(self):
        self.login()
        r = self.awsk("exec", "media", "--", "sh", "-c", "exit 3", check=False)
        self.assertEqual(r.returncode, 3)


class TokenHandling(Base):
    def test_token_never_on_command_line(self):
        self.login()
        log = os.path.join(self.tmp, "argv.log")
        self.env["AWS_STUB_LOG"] = log
        self.awsk("export", "media")
        self.awsk("refresh")
        with open(log) as f:
            argv = f.read()
        self.assertIn("get-role-credentials --cli-input-json file://", argv)
        self.assertIn("list-accounts --cli-input-json file://", argv)
        self.assertNotIn("tok-secret", argv)

    def test_input_file_is_removed(self):
        self.login()
        self.env["TMPDIR"] = os.path.join(self.tmp, "t")
        os.makedirs(self.env["TMPDIR"])
        self.awsk("export", "media")
        self.assertEqual(os.listdir(self.env["TMPDIR"]), [])


class Refresh(Base):
    def test_loads_accounts_and_keeps_favorites_and_aliases(self):
        self.login()
        self.write_cfg({"sso_session": "example", "favorites": FAVORITES,
                        "accounts": [{"name": "old", "id": "123456789012", "roles": [], "aliases": ["prod"]}]})
        self.awsk("refresh")
        cfg = self.read_cfg()
        accts = {a["id"]: a for a in cfg["accounts"]}
        self.assertEqual(set(accts), {"123456789012", "222222222222"})
        self.assertEqual(accts["123456789012"]["name"], "example-prod")
        self.assertEqual(accts["123456789012"]["aliases"], ["prod"])
        self.assertEqual(accts["222222222222"]["roles"], ["AdministratorAccess", "ReadOnlyAccess"])
        self.assertEqual(cfg["favorites"], FAVORITES)

    def test_single_sso_session_is_found_and_saved(self):
        self.login()
        shutil.rmtree(self.config_dir)
        self.awsk("refresh")
        self.assertEqual(self.read_cfg()["sso_session"], "example")

    def test_several_sessions_need_a_choice(self):
        self.login()
        shutil.rmtree(self.config_dir)
        self.write_aws_config(SESSION + "\n[sso-session other]\nsso_start_url = https://other.awsapps.com/start\n"
                              "sso_region = us-east-1\n")
        r = self.awsk("refresh", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("example, other", r.stderr)
        self.awsk("refresh", "--session", "example")
        self.assertEqual(self.read_cfg()["sso_session"], "example")

    def test_no_session_points_to_aws_configure_sso(self):
        shutil.rmtree(self.config_dir)
        self.write_aws_config("[default]\nregion = us-east-1\n")
        r = self.awsk("refresh", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("aws configure sso", r.stderr)

    def test_first_use_refreshes_automatically(self):
        self.login()
        shutil.rmtree(self.config_dir)
        out = self.awsk("export", "prod", "admin").stdout
        self.assertIn("set -gx AWSK_ACCOUNT 'example-prod'", out)
        self.assertEqual(len(self.read_cfg()["accounts"]), 2)


class Profile(Base):
    def test_writes_sso_profile_named_after_favorite(self):
        self.awsk("profile", "media")
        self.assertIn("[profile media]\nsso_session = example\nsso_account_id = 222222222222\n"
                      "sso_role_name = ReadOnlyAccess\nregion = us-west-2\n", self.aws_config())
        self.assertNotIn("AKIA", self.aws_config())

    def test_replaces_only_its_own_section(self):
        self.write_aws_config(SESSION + "\n[profile media]\nregion = old\n\n[profile other]\nregion = keep\n")
        self.awsk("profile", "media")
        cfg = self.aws_config()
        self.assertEqual(cfg.count("[profile media]"), 1)
        self.assertNotIn("region = old", cfg)
        self.assertIn(SESSION, cfg)
        self.assertIn("[profile other]\nregion = keep\n", cfg)

    def test_custom_name(self):
        self.awsk("profile", "prod", "admin", "--name", "p")
        self.assertIn("[profile p]\n", self.aws_config())


class Favorites(Base):
    def test_add_list_rm(self):
        self.awsk("fav", "add", "p", "prod", "admin", "us-east-2")
        fav = self.read_cfg()["favorites"]["p"]
        self.assertEqual(fav, {"account": "123456789012", "role": "AdministratorAccess",
                               "region": "us-east-2"})
        self.assertIn("p", self.awsk("fav").stdout)
        self.awsk("fav", "rm", "p")
        self.assertNotIn("p", self.read_cfg()["favorites"])

    def test_add_keeps_rest_of_config(self):
        self.awsk("fav", "add", "p", "prod", "admin")
        cfg = self.read_cfg()
        self.assertEqual(cfg["accounts"], ACCOUNTS)
        self.assertEqual(cfg["sso_session"], "example")

    def test_completion_names(self):
        self.assertEqual(self.awsk("_favs").stdout, "media\texample-media / ReadOnlyAccess\n")


class Who(Base):
    def test_who_reports_current(self):
        self.env.update({"AWSK_ACCOUNT": "example-media", "AWSK_ROLE": "ReadOnlyAccess",
                         "AWS_ACCESS_KEY_ID": "AKIAFAKE", "AWS_CREDENTIAL_EXPIRATION": "2100-01-01T00:00:00Z"})
        self.assertIn("example-media / ReadOnlyAccess", self.awsk("who").stdout)

    def test_who_without_keys_fails(self):
        self.assertNotEqual(self.awsk("who", check=False).returncode, 0)


@unittest.skipUnless(shutil.which("fish"), "fish not installed")
class FishWrapper(Base):
    def fish(self, script):
        fn = os.path.join(ROOT, "fish", "functions", "awsk.fish")
        r = subprocess.run(["fish", "--no-config", "-c", f"source {fn}; {script}"], env=self.env,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_export_sets_shell_variables(self):
        self.login()
        self.assertEqual(self.fish("awsk media; echo $AWS_ACCESS_KEY_ID $AWS_REGION").strip(),
                         "AKIAFAKE us-west-2")

    def test_clear(self):
        self.login()
        self.assertEqual(self.fish("awsk media; awsk clear; echo \"[$AWS_ACCESS_KEY_ID]\"").strip(), "[]")

    def test_failed_export_leaves_shell_alone(self):
        self.login()
        out = self.fish("set -gx AWS_ACCESS_KEY_ID keep; awsk nothing-like-this; echo $AWS_ACCESS_KEY_ID")
        self.assertEqual(out.strip(), "keep")

    def test_subcommands_pass_through(self):
        self.assertIn("media", self.fish("awsk fav"))
        self.login()
        self.fish("awsk refresh")
        self.assertEqual(len(self.read_cfg()["accounts"]), 2)


if __name__ == "__main__":
    unittest.main()
