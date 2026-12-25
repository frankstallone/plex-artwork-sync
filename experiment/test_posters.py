"""Installed poster commands with fake Plex, real Blood and a fake provider only."""
import io
import json
import sys
import unittest
from pathlib import Path

from PIL import Image
from consumer_cli import service

FAKE = r'''
import json, os, sys
from pathlib import Path
home = Path.home()
assert "PLEX_TOKEN" not in os.environ
a = sys.argv[1:]
with (home / "calls").open("a") as log:
    print(json.dumps(a), file=log)
if a[:2] == ["model", "get"]:
    fields = [
        dict(name="image_references",type="array"),
        dict(name="resolution", type="string", enum=["2k", "4k"]),
    ]
    fields += [dict(name="prompt", type="string", required=True),
               dict(name="aspect_ratio", type="string", enum=["2:3"])]
    if a[2] == "nano_banana_3":
        fields.append(dict(name="thinking_level",type="string",enum=["high","medium"]))
    if (home / "bad-schema").exists():
        fields.append(dict(name="video",type="string",required=True))
    print(json.dumps(dict(job_type=a[2],type="image",params=fields)))
elif a[:2] == ["generate", "cost"]:
    print((home / "price").read_text())
elif a[:2] == ["generate", "create"]:
    assert a[-3:] == ["--wait", "--wait-timeout", "12m"]
    pending = json.loads((home / "draft output/result.json").read_text())
    assert pending["state"] == "submitting"
    if (home / "fail").exists():
        sys.exit(42)
    print("https://example.invalid/poster.png?temporary=123")
else:
    sys.exit(9)
'''


def image(width):
    buf = io.BytesIO()
    Image.new("RGB", (width, 153)).save(buf, "PNG")
    return buf.getvalue()


class PosterCommands(unittest.TestCase):
    def setUp(self):
        rows = [dict(type="movie", ratingKey=str(i), title=title, year=year,
                     thumb=f"/library/metadata/{i}/thumb/321")
                for i, (title, year) in enumerate([("Movie", 1988), ("Movie", 2000),
                                                  ("Other", 1999), ("Bad", 2020)])]
        rows[-1]["thumb"] = "/library/metadata/1/thumb"
        paths = {
            "/library/sections": b'{"MediaContainer":{"Directory":[{"key":"8","title":"Movies","type":"movie"}]}}',
            "/library/sections/8/all": json.dumps({"MediaContainer": {"Metadata": rows}}).encode(),
            "/library/metadata/0/thumb/321": image(97),
            "/library/metadata/1/thumb/321": image(500),
            "/library/metadata/2/thumb/321": image(78),
        }
        self.state, self.run_cli, self.requests = self.enterContext(service(paths, fake_provider=True))
        self.home = self.state.parent
        self.output = self.home / "draft output"
        fake = self.home / "bin/higgsfield"
        fake.parent.mkdir()
        fake.write_text(f"#!{sys.executable}\n" + FAKE)
        fake.chmod(0o700)
        self.price = self.home / "price"
        self.price.write_text('{"credits":2.50}')
        self.select = ["poster-draft", "--title", "Movie", "--year", "1988"]
        self.execute = ["--execute", "--max-credits", "2.5", "--output", str(self.output)]

    def tearDown(self):
        self.assertFalse(self.state.exists())
        self.assertFalse((self.home / ".local/state").exists())
        self.assertTrue(all(m == "GET" for m, _, _ in self.requests))

    def calls(self):
        return [json.loads(line) for line in (self.home / "calls").read_text().splitlines()]

    def test_audit_order_threshold_and_bad_paths(self):
        output = self.run_cli("poster-audit")[0]
        self.assertIn("Measured 3/4 selected posters, 2 below 500px, 1 unavailable", output)
        self.assertLess(output.index("78x153"), output.index("97x153"))
        self.assertNotIn("500x153", output)
        self.assertEqual(len(self.requests), 5)
        self.assertFalse((self.home / "calls").exists())

    def test_exact_target_live_schema_and_free_plan(self):
        for args in (["--title","Movie"], ["--title","movie"], ["--title","Mov"]):
            self.assertIn("exact", self.run_cli("poster-draft", *args, status=1)[0])
        self.run_cli(*self.select, "--model", "--help-me", status=2)
        self.run_cli(*self.select, "--execute", status=2)
        self.assertFalse((self.home / "calls").exists())
        (self.home / "bad-schema").touch()
        self.run_cli(*self.select, "--model", "nano_banana_3", status=1)
        (self.home / "bad-schema").unlink()
        self.run_cli(*self.select, "--resolution", "9k", status=1)
        plan = self.run_cli(*self.select, "--mode", "restore")[0]
        self.assertIn("Plan only", plan)
        self.assertIn('"model": "seedream_v5_pro"', plan)
        self.assertIn('"thinking_level": ""', plan)
        self.assertIn("Omit any unreadable credit text", plan)
        self.assertIn('"reference": true', plan)
        self.assertEqual(len(self.requests), 2)
        self.assertTrue(all(a[:2] == ["model", "get"] for a in self.calls()))
        self.assertFalse(self.output.exists())

    def test_reimagine_high_and_separate_argv(self):
        brief = "A; $(touch never) 'quoted' --wait"
        self.run_cli(*self.select, "--brief", brief, "--model", "nano_banana_3",
                     "--thinking-level", "high", *self.execute)
        schema, quote, submit = self.calls()
        self.assertEqual(quote[2:-1], submit[2:-3])
        self.assertEqual(schema[2], "nano_banana_3")
        self.assertNotIn("--image-references", submit)
        self.assertIn(brief, submit[submit.index("--prompt")+1])
        self.assertEqual(submit[submit.index("--thinking_level")+1], "high")
        self.assertEqual(submit[submit.index("--aspect_ratio")+1], "2:3")
        self.assertFalse((self.home / "never").exists())
        self.assertEqual(len(self.requests), 2)
        receipt = json.loads((self.output / "result.json").read_text())
        self.assertEqual(receipt["state"], "generated")
        self.assertEqual(receipt["result"], "https://example.invalid/poster.png")
        self.assertEqual(receipt["plan"]["rating_key"], "0")

    def test_disallowed_jobs_never_reach_plex_or_provider(self):
        for args in (["--mode", "upscale"], ["--model", "bytedance_image_upscale"],
                     ["--model", "future_image"], ["--thinking-level", "high"],
                     ["--model", "nano_banana_3", "--thinking-level", "medium"],
                     ["--model", "nano_banana_3", "--thinking-level", "minimal"]):
            self.run_cli(*self.select, *args, *self.execute, status=2)
            self.assertFalse(self.requests)
        self.assertFalse((self.home / "calls").exists())
        self.assertFalse(self.output.exists())

    def test_restore_uses_exact_source_and_automatic_high_thinking(self):
        self.run_cli(*self.select, "--mode", "restore", "--model", "nano_banana_3", *self.execute)
        _, quote, submit = self.calls()
        self.assertEqual(quote[2:-1], submit[2:-3])
        self.assertEqual(submit[2], "nano_banana_3")
        self.assertEqual(submit[submit.index("--aspect_ratio")+1], "2:3")
        self.assertEqual(submit[submit.index("--thinking_level")+1], "high")
        prompt = submit[submit.index("--prompt")+1]
        self.assertIn("exact title “Movie”", prompt)
        self.assertIn("legible", prompt)
        self.assertIn("Never invent credits", prompt)
        original = Path(submit[submit.index("--image-references")+1])
        self.assertEqual(original.read_bytes(), image(97))
        self.assertEqual(original.parent, self.output)
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o700)

    def test_cost_guard_rejects_malformed_prices_and_over_budget(self):
        for i, price in enumerate(("2.500001", "null", "-1", "false", "1e999", '"0"')):
            self.price.write_text('{"credits":' + price + '}')
            self.run_cli(*self.select, *self.execute[:-1], str(self.home / str(i)), status=1)
        self.assertTrue(all("create" not in a for a in self.calls()))

    def test_uncertain_outcome_never_retries(self):
        (self.home / "fail").touch()
        args = [*self.select, "--mode", "restore", *self.execute]
        self.assertIn("history", self.run_cli(*args, status=1)[0])
        self.assertIn("fresh", self.run_cli(*args, status=1)[0])
        self.assertEqual(sum("create" in a for a in self.calls()), 1)
        self.assertEqual(json.loads((self.output / "result.json").read_text())["state"], "submitting")
        self.assertEqual((self.output / "original.png").read_bytes(), image(97))


if __name__ == "__main__":
    unittest.main()
