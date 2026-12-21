import contextlib
import io
import json
import sys
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/pixai/scripts"))
import pixai


def response(payload, content_type="application/json"):
    stream = io.BytesIO(
        payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    )
    stream.headers = Message()
    stream.headers["Content-Type"] = content_type
    return stream


class PixAITest(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(
            patch.dict(pixai.os.environ, {"PIXAI_API_KEY": "mock"})
        )
        self.http = self.stack.enter_context(patch.object(pixai, "request"))
        self.sleep = self.stack.enter_context(patch.object(pixai.time, "sleep"))
        self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.stack.enter_context(contextlib.redirect_stderr(io.StringIO()))

    def test_previews_are_offline(self):
        for args in (
            ["search", "--type", "LORA"],
            ["version", "123"],
            ["sizes", "123"],
            [
                "generate",
                "--model",
                "123",
                "--prompt",
                "Forest",
                "--lora",
                "456",
                "0.5",
            ],
            ["upload", "reference.png"],
        ):
            with self.subTest(args=args):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(pixai.main(args + ["--dry-run"]), 0)
                self.assertIn("https://api.pixai.art/v2/", out.getvalue())
        self.http.assert_not_called()

    def test_upload_sends_raw_bytes_without_api_auth(self):
        self.http.side_effect = [
            response(
                {"uploadUrl": "https://storage.example/file", "externalId": "ext"}
            ),
            response(b""),
            response({"id": "456"}),
        ]
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / "reference.png"
            image.write_bytes(b"fake image")
            self.assertEqual(pixai.main(["upload", str(image), "--run"]), 0)
        put = self.http.call_args_list[1]
        self.assertEqual(put.args, ("PUT", "https://storage.example/file"))
        self.assertEqual(
            put.kwargs,
            {
                "headers": {"Content-Type": "image/png"},
                "data": b"fake image",
            },
        )
        self.assertEqual(
            json.loads(self.http.call_args.kwargs["data"]),
            {
                "externalId": "ext",
                "isEphemeral": True,
            },
        )

    def test_generation_retries_404_resolves_and_saves(self):
        self.http.side_effect = [
            response({"id": "987"}),
            HTTPError("", 404, "", {}, None),
            response(
                {
                    "status": "completed",
                    "paidQuota": 42,
                    "outputs": {"mediaIds": ["321"], "mediaUrls": [None]},
                }
            ),
            response(
                [
                    {
                        "id": "321",
                        "urls": [
                            {
                                "variant": "PUBLIC",
                                "url": "https://storage.example/result",
                            },
                        ],
                    }
                ]
            ),
            response(b"result", "image/png"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(
                    pixai.main(
                        [
                            "generate",
                            "--model",
                            "123",
                            "--prompt",
                            "Forest",
                            "--context-image",
                            "456",
                            "--output",
                            folder,
                            "--run",
                        ]
                    ),
                    0,
                )
            self.assertEqual((Path(folder) / "987-1.png").read_bytes(), b"result")
        self.assertIn("Credits consumed: 42", out.getvalue())
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [2, 4])
        self.assertEqual(self.http.call_args.kwargs, {})
        self.assertEqual(
            json.loads(self.http.call_args_list[0].kwargs["data"]),
            {
                "modelVersionId": "123",
                "prompt": "Forest",
                "contextImages": ["456"],
            },
        )

    def test_queue_full_does_not_retry_creation(self):
        self.http.side_effect = HTTPError(
            "", 403, "", {}, response({"code": "WAITING_NUM_EXCEEDED"})
        )
        with contextlib.redirect_stderr(io.StringIO()) as error:
            self.assertEqual(
                pixai.main(
                    [
                        "generate",
                        "--model",
                        "123",
                        "--prompt",
                        "Forest",
                        "--run",
                    ]
                ),
                1,
            )
        self.assertIn("10 waiting tasks", error.getvalue())
        self.http.assert_called_once()
        self.sleep.assert_not_called()

    def test_four_references_rejected_before_request(self):
        self.assertEqual(
            pixai.main(
                [
                    "generate",
                    "--model",
                    "123",
                    "--prompt",
                    "Forest",
                    "--run",
                    "--context-image",
                    "1",
                    "--context-image",
                    "2",
                    "--context-image",
                    "3",
                    "--context-image",
                    "4",
                ]
            ),
            1,
        )
        self.http.assert_not_called()
