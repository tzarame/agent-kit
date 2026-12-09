"""test_readme.py - the README gives only commands bin/kit has (install-modes 5.2): each `kit WORD` and
`bin/kit WORD` in the code of the README is a command of kit/cli.py, and the keys of `kit setup` it gives are keys of
install/keys.sh or --remove.
    python3 -m unittest discover -s tests"""
import os, re, unittest

from kit import cli
from kit.io import ROOT

CODE = re.compile(r"^```\n(.*?)^```|`([^`]+)`", re.M | re.S)
COMMAND = re.compile(r"(?:^|[\s/])kit ([a-z][a-z-]*)")
SETUP_KEY = re.compile(r"kit setup ((?:--[a-z-]+\s*)+)")


def unknown(text, commands):
    """the words given after kit in the code of text (`...` and ``` blocks) that are not commands"""
    code = "\n".join(a or b for a, b in CODE.findall(text))
    return sorted({w for w in COMMAND.findall(code) if w not in commands})


class TheReadme(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            self.text = f.read()

    def test_each_command_is_one_of_bin_kit(self):
        self.assertEqual(unknown(self.text, set(cli.COMMANDS) | {"help"}), [])      # kit help is read before them

    def test_each_key_of_kit_setup_is_known(self):
        with open(os.path.join(ROOT, "install", "keys.sh"), encoding="utf-8") as f:
            keys = set(re.findall(r"^\s+(--[a-z-]+)", f.read(), re.M)) | {"--remove"}
        given = {k for m in SETUP_KEY.findall(self.text) for k in m.split()}
        self.assertEqual(sorted(given - keys), [])

    def test_a_command_the_kit_does_not_have_is_named(self):
        self.assertEqual(unknown("run `kit foo` then `CLONE/bin/kit start P`", cli.COMMANDS), ["foo"])


if __name__ == "__main__":
    unittest.main()
