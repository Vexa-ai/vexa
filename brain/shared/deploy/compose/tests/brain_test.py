"""Does ./brain keep what people wrote, and their keys?   python3 brain/shared/deploy/compose/tests/brain_test.py

The script stands in a folder of its own. In the place of Docker stands a program that writes down what it is asked, and that makes a key as
the image would."""
import os
import shutil
import subprocess
import tempfile
import unittest

COMPOSE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCKER = """#!/bin/sh
printf '%s\\n' "$*" >> "$ASKED"
case "$*" in
  "compose version --short") echo 2.29.0;;
  "volume inspect"*) [ -e "$(dirname "$0")/there-is-a-database" ]; exit;;
  *" keys") cat > /dev/null; mkdir -p secrets/brain-admin; date +%s%N > secrets/brain-admin/machine.key;;
esac
"""


class Brain(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.top)
        self.folder = os.path.join(self.top, "compose")
        os.makedirs(self.folder)
        shutil.copy(os.path.join(COMPOSE, "brain"), self.folder)
        self.release("one")
        docker = os.path.join(self.top, "docker")
        with open(docker, "w") as f:
            f.write(DOCKER)
        os.chmod(docker, 0o755)

    def release(self, name, edge="edge:%s"):
        with open(os.path.join(self.folder, "images.env"), "w") as f:
            f.write("BRAIN_IMAGE=brain:%s\nEDGE_IMAGE=%s\nPOSTGRES_IMAGE=postgres:17\n" % (name, edge.replace("%s", name)))

    def image(self):
        with open(os.path.join(self.folder, ".env")) as f:
            return dict(line.split("=", 1) for line in f.read().splitlines())["BRAIN_IMAGE"]

    def run_it(self, *words):
        """-> (exit, what Docker was asked)"""
        asked = os.path.join(self.top, "asked")
        open(asked, "w").close()
        env = {"PATH": self.top + os.pathsep + os.environ["PATH"], "HOME": self.top, "ASKED": asked}
        done = subprocess.run(["bash", os.path.join(self.folder, "brain"), *words], env=env, capture_output=True, text=True, timeout=60)
        with open(asked) as f:
            return done.returncode, f.read()

    def key(self):
        with open(os.path.join(self.folder, "secrets", "brain-admin", "machine.key")) as f:
            return f.read()

    def test_a_second_install_leaves_the_keys_as_they_were(self):
        self.assertEqual(self.run_it("install", "keeper@example.test")[0], 0)
        before = self.key()
        code, asked = self.run_it("install")
        self.assertEqual(code, 0)
        self.assertNotIn(" keys", asked)
        self.assertEqual(self.key(), before)

    def test_no_new_keys_beside_a_database_that_has_its_own(self):
        open(os.path.join(self.top, "there-is-a-database"), "w").close()
        code, asked = self.run_it("install", "keeper@example.test")
        self.assertNotEqual(code, 0)
        self.assertNotIn(" keys", asked)

    def test_the_way_back_takes_the_images_before_and_leaves_the_database(self):
        self.run_it("install", "keeper@example.test")
        self.release("two", edge="")
        self.assertNotEqual(self.run_it("install")[0], 0)      # images.env names no Edge: refused, and nothing of it is kept
        self.release("two")
        self.run_it("install")
        self.run_it("install")                                 # tried twice: the one before is still the first
        self.assertEqual(self.image(), "brain:two")
        code, asked = self.run_it("back")
        self.assertEqual((code, self.image()), (0, "brain:one"))
        self.assertIn("--no-deps api edge", asked)
        self.assertNotIn("run --rm database", asked)

    def test_only_the_whole_words_take_away_what_people_wrote(self):
        self.run_it("install", "keeper@example.test")
        for words in (["stop"], ["uninstall"], ["uninstall", "--yes"]):
            _, asked = self.run_it(*words)
            self.assertNotIn(" -v", asked, words)
            self.assertTrue(self.key(), words)
        _, asked = self.run_it("uninstall", "--with-all-data")
        self.assertIn("down -v", asked)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "secrets")))


if __name__ == "__main__":
    unittest.main()
