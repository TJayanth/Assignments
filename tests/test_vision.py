import base64
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from triage import llm, vision  # noqa: E402

SEEN = {"description": "A meter.", "meter_id": "mtr-48213", "display_code": "E-04",
        "supply_status": None, "hazard": "none", "confidence": "high"}


def reply(content, done_reason="stop"):
    return {"message": {"content": content}, "done_reason": done_reason,
            "total_duration": 2e9, "eval_count": 10, "prompt_eval_count": 700}


class ImageStepTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.image = Path(folder.name) / "photo.png"
        Image.new("RGB", (40, 30)).save(self.image)
        self.calls = []

    def observe(self, *replies):
        queue = list(replies)

        def chat(model, messages, **settings):
            self.calls.append((messages, settings))
            next_reply = queue.pop(0)
            if isinstance(next_reply, Exception):
                raise next_reply
            return next_reply

        return vision.observe(self.image, chat=chat)

    def test_observation_stays_linked_to_the_image(self):
        result = self.observe(reply(json.dumps(SEEN)))
        self.assertEqual(result["image"], self.image.as_posix())
        self.assertEqual(result["observation"]["meter_id"], "MTR-48213")
        messages, settings = self.calls[0]
        self.assertEqual(base64.b64decode(messages[0]["images"][0]), self.image.read_bytes())
        self.assertIs(settings["think"], True)
        self.assertEqual(settings["options"]["num_ctx"], 4096)

    def test_large_photo_is_shrunk_before_sending(self):
        Image.new("RGB", (4000, 3000)).save(self.image)
        with Image.open(io.BytesIO(vision.image_bytes(self.image))) as sent:
            self.assertEqual(sent.size, (vision.MAX_SIDE, vision.MAX_SIDE * 3 // 4))

    def test_empty_reply_is_retried_once_on_another_seed(self):
        result = self.observe(reply("", "length"), reply(json.dumps(SEEN)))
        self.assertIsNone(result["error"])
        self.assertEqual([a["seed"] for a in result["attempts"]], list(vision.SEEDS))

    def test_two_failures_give_no_observation(self):
        result = self.observe(llm.ModelError("HTTP 400"), reply("", "length"))
        self.assertIsNone(result["observation"])
        self.assertIn("length", result["error"])
        self.assertEqual(len(self.calls), 2)

    def test_badly_formed_meter_id_is_dropped(self):
        for given in ("MTR-482", "48213", None):
            result = self.observe(reply(json.dumps({**SEEN, "meter_id": given})))
            self.assertIsNone(result["observation"]["meter_id"], given)

    def test_text_that_is_not_a_code_is_dropped(self):
        result = self.observe(reply(json.dumps({**SEEN, "display_code": "METER OFFLINE"})))
        self.assertIsNone(result["observation"]["display_code"])


if __name__ == "__main__":
    unittest.main()
