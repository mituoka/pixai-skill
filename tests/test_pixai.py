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
            ["resume", "987"],
        ):
            with self.subTest(args=args):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(pixai.main(args + ["--dry-run"]), 0)
                self.assertIn("https://api.pixai.art/v2/", out.getvalue())
        self.http.assert_not_called()

    def test_commercial_preview_checks_all_versions_and_blocks_personal_use(self):
        args = [
            "generate",
            "--model",
            "123",
            "--prompt",
            "Forest",
            "--lora",
            "456",
            "0.5",
            "--commercial",
        ]
        for use in ("COMMERCIAL", "PERSONAL", None):
            with self.subTest(use=use):
                self.http.reset_mock()
                self.http.side_effect = [
                    response({"id": "123", "modelId": "12"}),
                    response({"id": "12", "permittedUse": "COMMERCIAL"}),
                    response({"id": "456", "modelId": "45"}),
                    response({"id": "45", "permittedUse": use}),
                ]
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    cli = args if use == "COMMERCIAL" else args + ["--run"]
                    self.assertEqual(pixai.main(cli), 0 if use == "COMMERCIAL" else 1)
                self.assertIn("Model version 123: COMMERCIAL", out.getvalue())
                self.assertIn(use or "permittedUse unavailable", out.getvalue())
                self.assertEqual(
                    '"method": "POST"' in out.getvalue(), use == "COMMERCIAL"
                )
                self.assertEqual(
                    [call.args for call in self.http.call_args_list],
                    [
                        ("GET", pixai.BASE + path)
                        for path in (
                            "/generation-model-version/123",
                            "/generation-model/12",
                            "/generation-model-version/456",
                            "/generation-model/45",
                        )
                    ],
                )

    def test_commercial_run_records_verified_lora_weight_and_permission(self):
        self.http.side_effect = [
            response({"id": "123", "modelId": "12"}),
            response({"id": "12", "permittedUse": "COMMERCIAL"}),
            response({"id": "456", "modelId": "45"}),
            response({"id": "45", "permittedUse": "COMMERCIAL"}),
            response({"id": "987"}),
            response(
                {
                    "status": "completed",
                    "outputs": {"mediaUrls": ["https://storage.example/image"]},
                }
            ),
            response(b"image", "image/png"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            args = [
                "generate",
                "--model",
                "123",
                "--lora",
                "456",
                "0.5",
                "--commercial",
                "--prompt",
                "Forest",
                "--run",
                "--output",
                folder,
            ]
            self.assertEqual(pixai.main(args), 0)
            record = json.loads((Path(folder) / "987-1.json").read_text())
            self.assertEqual(
                record["model"], {"versionId": "123", "permittedUse": "COMMERCIAL"}
            )
            self.assertEqual(
                record["loras"],
                [{"id": "456", "weight": 0.5, "permittedUse": "COMMERCIAL"}],
            )
        self.assertEqual(
            [call.args[0] for call in self.http.call_args_list],
            ["GET", "GET", "GET", "GET", "POST", "GET", "GET"],
        )

    def test_commercial_blocks_unverifiable_edit_and_video_models(self):
        for command in (
            [
                "redraw",
                "--base-image",
                "123",
                "--prompt",
                "Forest",
                "--strength",
                "0.5",
            ],
            ["frame-video", "--model", "tbkv1.0.1", "--first-frame", "123"],
        ):
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                self.assertEqual(pixai.main(command + ["--commercial", "--run"]), 1)
            self.assertIn("verifiable model version ID", stderr.getvalue())
        self.http.assert_not_called()

    def test_video_output_has_sidecar_and_scrubs_secrets(self):
        self.http.side_effect = [
            response({"id": "987"}),
            response({"status": "completed", "outputs": {"videoMediaId": "555"}}),
            response([{"id": "555", "fileUrl": "https://storage.example/signed"}]),
            response(b"video", "video/mp4"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(
                pixai.main(
                    [
                        "frame-video",
                        "--model",
                        "tbkv1.0.1",
                        "--first-frame",
                        "123",
                        "--prompt",
                        "Forest mock https://storage.example/?sig=hidden",
                        "--output",
                        folder,
                        "--run",
                    ]
                ),
                0,
            )
            self.assertEqual((Path(folder) / "987-1.mp4").read_bytes(), b"video")
            record = json.loads((Path(folder) / "987-1.json").read_text())
            self.assertEqual(record["operation"], "frame-video")
            self.assertEqual(record["taskId"], "987")
            self.assertEqual(record["prompt"], "Forest [redacted] [URL redacted]")
            self.assertTrue(record["timestampUtc"].endswith("+00:00"))
            self.assertEqual(record["model"], {"versionId": None, "permittedUse": None})
            self.assertEqual(record["loras"], [])
            self.assertEqual(self.http.call_args.kwargs, {})

    def test_video_save_failure_prints_recovery_command_without_url(self):
        url = "https://storage.example/movie.mp4?signature=hidden"
        for content_type in ("application/octet-stream", "video/mp4"):
            with (
                self.subTest(content_type=content_type),
                tempfile.TemporaryDirectory() as folder,
            ):
                existing = Path(folder) / "987-1.mp4"
                existing.write_bytes(b"existing")
                self.http.side_effect = [
                    response({"id": "987"}),
                    response(
                        {"status": "completed", "outputs": {"videoMediaId": "555"}}
                    ),
                    response([{"id": "555", "fileUrl": url}]),
                    response(b"video", content_type),
                ]
                stdout, stderr = io.StringIO(), io.StringIO()
                with (
                    contextlib.redirect_stdout(stdout),
                    contextlib.redirect_stderr(stderr),
                ):
                    result = pixai.main(
                        [
                            "frame-video",
                            "--model",
                            "tbkv1.0.1",
                            "--first-frame",
                            "123",
                            "--output",
                            folder,
                            "--run",
                        ]
                    )
                self.assertEqual(result, 1)
                self.assertIn("Task 987", stdout.getvalue())
                self.assertIn("resume 987 --run", stderr.getvalue())
                self.assertNotIn(url, stdout.getvalue() + stderr.getvalue())
                self.assertEqual(existing.read_bytes(), b"existing")

    def test_sidecar_collision_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as folder:
            media = Path(folder) / "987-1.png"
            sidecar = media.with_suffix(".json")
            sidecar.write_text("existing")
            with self.assertRaises(FileExistsError):
                pixai.save_media(media, b"image", {"taskId": "987"})
            self.assertEqual(sidecar.read_text(), "existing")
            self.assertFalse(media.exists())

    def test_readmes_cover_commercial_use(self):
        root = Path(__file__).resolve().parents[1]
        for filename, heading, (age, legal, minors, realism), guidelines in (
            (
                "README.md",
                "## Commercial use",
                (
                    "18 or older",
                    "not legal advice",
                    "sexual depictions of minors",
                    "photorealistic sensitive content",
                ),
                "https://blog.pixai.art/en/content-guidelines/",
            ),
            (
                "README.ja.md",
                "## 商用利用",
                (
                    "18 歳以上",
                    "法的助言ではありません",
                    "未成年の性的表現",
                    "実写風のセンシティブ表現",
                ),
                "https://blog.pixai.art/ja/content-guidelines-ja-2/",
            ),
        ):
            with self.subTest(filename=filename):
                section = (root / filename).read_text().split(heading, 1)[1]
                for requirement in (
                    age,
                    legal,
                    minors,
                    realism,
                    "permittedUse",
                    "--commercial",
                    "https://platform.pixai.art/en/docs/about/copyright",
                    "https://pixai.art/terms",
                    guidelines,
                ):
                    self.assertIn(requirement, section)

    def test_editing_requests(self):
        cases = (
            ("outfit-swap", "preset", {"outfit": {"option": "kimono"}}),
            ("appearance", "hair-color", {"color": {"color": "#112233"}}),
            ("expression", "default", {"expression": {"option": "smile"}}),
            ("pose-tweaks", "describe", {"pose": {"text": "turn left"}}),
            ("restyle", "default", {"style": {"option": "chibi"}}),
        )
        model = "2084181602237314823"
        with tempfile.TemporaryDirectory() as folder:
            for tool, mode, values in cases:
                with self.subTest(tool=tool):
                    self.http.reset_mock()
                    self.http.side_effect = [
                        response({"id": "987"}),
                        response(
                            {
                                "status": "completed",
                                "outputs": {
                                    "mediaUrls": ["https://storage.example/image.png"],
                                },
                            }
                        ),
                        response(b"image", "image/png"),
                    ]
                    args = [
                        "toolbox",
                        tool,
                        "--mode",
                        mode,
                        "--subject",
                        "123",
                        "--model",
                        model,
                        "--values",
                        json.dumps(values),
                        "--output",
                        str(Path(folder) / tool),
                    ]
                    self.assertEqual(pixai.main(args), 0)
                    self.http.assert_not_called()
                    self.assertEqual(pixai.main(args + ["--run"]), 0)
                    call = self.http.call_args_list[0]
                    self.assertEqual(call.args, ("POST", pixai.BASE + "/image/create"))
                    self.assertEqual(
                        json.loads(call.kwargs["data"])["toolbox"],
                        {
                            "key": tool,
                            "mode": mode,
                            "values": values,
                            "subject": "123",
                        },
                    )

    def test_redraw_is_maskless(self):
        with tempfile.TemporaryDirectory() as folder:
            self.http.side_effect = [
                response({"id": "987"}),
                response(
                    {
                        "status": "completed",
                        "outputs": {
                            "mediaUrls": ["https://storage.example/image.png"],
                        },
                    }
                ),
                response(b"image", "image/png"),
            ]
            args = [
                "redraw",
                "--base-image",
                "123",
                "--prompt",
                "Forest",
                "--strength",
                "0.5",
                "--sdedit-preset",
                "creative",
                "--output",
                folder,
            ]
            self.assertEqual(pixai.main(args), 0)
            self.http.assert_not_called()
            self.assertEqual(pixai.main(args + ["--run"]), 0)
            call = self.http.call_args_list[0]
            self.assertEqual(call.args, ("POST", pixai.BASE + "/gen-task/inpaint"))
            self.assertEqual(
                json.loads(call.kwargs["data"]),
                {
                    "modelPreset": "v1",
                    "fillType": "inpaint",
                    "baseImageMediaId": "123",
                    "prompt": "Forest",
                    "strength": 0.5,
                    "sdeditPreset": "creative",
                },
            )

    def test_masked_editing_requests(self):
        with tempfile.TemporaryDirectory() as folder:
            for operation in ("inpaint", "outpaint"):
                with self.subTest(operation=operation):
                    self.http.reset_mock()
                    self.http.side_effect = [
                        response({"id": "987"}),
                        response(
                            {
                                "status": "completed",
                                "outputs": {
                                    "mediaUrls": ["https://storage.example/image.png"],
                                },
                            }
                        ),
                        response(b"image", "image/png"),
                    ]
                    args = [
                        operation,
                        "--base-image",
                        "123",
                        "--mask",
                        "456",
                        "--masked-image",
                        "789",
                        "--output",
                        str(Path(folder) / operation),
                    ]
                    self.assertEqual(pixai.main(args), 0)
                    self.http.assert_not_called()
                    self.assertEqual(pixai.main(args + ["--run"]), 0)
                    call = self.http.call_args_list[0]
                    self.assertEqual(
                        call.args, ("POST", pixai.BASE + "/gen-task/inpaint")
                    )
                    self.assertEqual(
                        json.loads(call.kwargs["data"]),
                        {
                            "modelPreset": "v1",
                            "fillType": operation,
                            "baseImageMediaId": "123",
                            "maskMediaId": "456",
                            "maskedImageMediaId": "789",
                            "prompt": "",
                        },
                    )

    def test_inpaint_constraints_request(self):
        self.http.return_value = response({"minWidth": 512})
        self.assertEqual(pixai.main(["inpaint-constraints"]), 0)
        self.http.assert_not_called()
        self.assertEqual(pixai.main(["inpaint-constraints", "--run"]), 0)
        self.assertEqual(
            self.http.call_args.args,
            (
                "GET",
                pixai.BASE + "/gen-task/inpaint/constraints?modelPreset=v1",
            ),
        )

    def test_palette_and_capabilities_lookups(self):
        for args, path in (
            (["palettes", "--lang", "ja"], "/color-palettes/presets?lang=ja"),
            (["capabilities", "123"], "/generation-model/123/capabilities"),
        ):
            with self.subTest(args=args):
                self.http.reset_mock()
                self.http.return_value = response([])
                self.assertEqual(pixai.main(args), 0)
                self.http.assert_not_called()
                self.assertEqual(pixai.main(args + ["--run"]), 0)
                self.assertEqual(self.http.call_args.args, ("GET", pixai.BASE + path))

    def test_video_requests_and_results(self):
        for operation, options, expected in (
            ("frame-video", ["--first-frame", "123"], {"firstFrameMediaId": "123"}),
            (
                "reference-video",
                ["--image", "123", "--audio", "456"],
                {"referenceImageMediaIds": ["123"], "referenceAudioMediaIds": ["456"]},
            ),
        ):
            with self.subTest(operation=operation):
                self.http.reset_mock()
                self.http.side_effect = [
                    response({"id": "987"}),
                    response(
                        {"status": "completed", "outputs": {"videoMediaId": "555"}}
                    ),
                    response(
                        [{"id": "555", "fileUrl": "https://storage.example/movie.mp4"}]
                    ),
                ]
                args = [
                    operation,
                    "--model",
                    "tbkv1.0.1",
                    "--no-generate-audio",
                    *options,
                ]
                notice = io.StringIO()
                with contextlib.redirect_stderr(notice):
                    self.assertEqual(pixai.main(args), 0)
                self.assertIn("credits", notice.getvalue())
                self.http.assert_not_called()
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(pixai.main(args + ["--run"]), 0)
                post, poll, lookup = self.http.call_args_list
                self.assertEqual(
                    post.args, ("POST", pixai.BASE + f"/{operation}/create")
                )
                self.assertEqual(
                    json.loads(post.kwargs["data"]),
                    {
                        "model": "tbkv1.0.1",
                        "generateAudio": False,
                        **expected,
                    },
                )
                self.assertEqual(poll.args, ("GET", pixai.BASE + "/task/987"))
                self.assertEqual(
                    lookup.args, ("GET", pixai.BASE + "/media/batch?ids=555")
                )
                self.assertIn("https://storage.example/movie.mp4", out.getvalue())

    def test_resume_video_uses_only_get_requests(self):
        self.http.side_effect = [
            response(
                {
                    "status": "completed",
                    "outputs": {
                        "videoMediaId": "555",
                        "mediaIds": ["poster"],
                    },
                }
            ),
            response([{"id": "555", "fileUrl": "https://storage.example/movie.mp4"}]),
        ]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(pixai.main(["resume", "987"]), 0)
            self.http.assert_not_called()
            self.assertEqual(pixai.main(["resume", "987", "--run"]), 0)
        self.assertEqual(
            [call.args for call in self.http.call_args_list],
            [
                ("GET", pixai.BASE + "/task/987"),
                ("GET", pixai.BASE + "/media/batch?ids=555"),
            ],
        )
        self.assertIn("https://storage.example/movie.mp4", out.getvalue())

    def test_audio_upload_request(self):
        self.http.side_effect = [
            response(
                {"uploadUrl": "https://storage.example/audio", "externalId": "ext"}
            ),
            response(b""),
            response({"id": "123"}),
        ]
        with tempfile.TemporaryDirectory() as folder:
            clip = Path(folder) / "voice.mp3"
            args = ["upload-audio", str(clip)]
            self.assertEqual(pixai.main(args), 0)
            self.http.assert_not_called()
            clip.write_bytes(b"audio")
            self.assertEqual(pixai.main(args + ["--run"]), 0)
        target, put, register = self.http.call_args_list
        self.assertEqual(target.args, ("POST", pixai.BASE + "/media/audio/upload-url"))
        self.assertEqual(put.args, ("PUT", "https://storage.example/audio"))
        self.assertEqual(
            put.kwargs, {"headers": {"Content-Type": "audio/mpeg"}, "data": b"audio"}
        )
        self.assertEqual(register.args, ("POST", pixai.BASE + "/media/audio/register"))
        self.assertEqual(json.loads(register.kwargs["data"]), {"externalId": "ext"})

    def test_media_info_request(self):
        self.http.return_value = response({"id": "123"})
        self.assertEqual(pixai.main(["media-info", "123"]), 0)
        self.http.assert_not_called()
        self.assertEqual(pixai.main(["media-info", "123", "--run"]), 0)
        self.assertEqual(
            self.http.call_args.args, ("GET", pixai.BASE + "/media/123/info")
        )

    def test_image_webhook_is_previewed_and_sent(self):
        callback = "https://hooks.example/pixai?project=1"
        for options in (
            ["generate", "--model", "123", "--prompt", "forest"],
            [
                "toolbox",
                "restyle",
                "--mode",
                "default",
                "--model",
                "2084181602237314823",
                "--subject",
                "123",
            ],
        ):
            with (
                self.subTest(operation=options[0]),
                tempfile.TemporaryDirectory() as folder,
            ):
                self.http.reset_mock()
                self.http.side_effect = [
                    response({"id": "987"}),
                    response(
                        {
                            "status": "completed",
                            "outputs": {
                                "mediaUrls": ["https://storage.example/image.png"],
                            },
                        }
                    ),
                    response(b"image", "image/png"),
                ]
                args = [*options, "--callback-url", callback, "--output", folder]
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(pixai.main(args), 0)
                self.http.assert_not_called()
                self.assertEqual(
                    json.loads(out.getvalue().splitlines()[0])["body"]["callbackUrl"],
                    callback,
                )
                self.assertEqual(pixai.main(args + ["--run"]), 0)
                post, poll, _ = self.http.call_args_list
                self.assertEqual(
                    json.loads(post.kwargs["data"])["callbackUrl"], callback
                )
                self.assertEqual(poll.args, ("GET", pixai.BASE + "/task/987"))

    def test_callback_requires_public_https_url(self):
        for callback in (
            "file:///tmp/hook",
            "http://hooks.example/",
            "https://localhost/",
            "https://host.localhost./",
            "https://127.0.0.1/",
            "https://169.254.169.254/",
            "https://10.0.0.1/",
            "https://192.168.0.1/",
            "https://[::1]/",
            "https://[::ffff:127.0.0.1]/",
            "https://[fc00::1]/",
            "https://2130706433/",
            "https://user@hooks.example/",
            "https://hooks.example/#fragment",
        ):
            with self.subTest(callback=callback):
                self.assertEqual(
                    pixai.main(
                        [
                            "generate",
                            "--model",
                            "123",
                            "--prompt",
                            "forest",
                            "--callback-url",
                            callback,
                            "--run",
                        ]
                    ),
                    1,
                )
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
            record = json.loads((Path(folder) / "987-1.json").read_text())
            self.assertEqual(
                record["model"], {"versionId": "123", "permittedUse": None}
            )
            self.assertEqual(record["prompt"], "Forest")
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
        with (
            tempfile.TemporaryDirectory() as folder,
            contextlib.redirect_stderr(io.StringIO()) as error,
        ):
            self.assertEqual(
                pixai.main(
                    [
                        "generate",
                        "--model",
                        "123",
                        "--prompt",
                        "Forest",
                        "--output",
                        folder,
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

    def test_quick_reference_commands_preview(self):
        skill = Path(pixai.__file__).resolve().parents[1] / "SKILL.md"
        rows = [line for line in skill.read_text().splitlines() if line.startswith("|")]
        commands = [row.split("`")[1].split() for row in rows[2:]]
        self.assertEqual(
            [command[0] for command in commands], ["generate", "search", "upload"]
        )
        substitutions = {"VERSION_ID": "123", "PATH": "reference.png"}
        for command in commands:
            self.assertNotIn("--run", command)
            self.assertEqual(
                pixai.main([substitutions.get(arg, arg) for arg in command]), 0
            )
        self.http.assert_not_called()

    def test_generation_prepares_output_only_for_run(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "nested" / "images"
            args = [
                "generate",
                "--model",
                "123",
                "--prompt",
                "Forest",
                "--output",
                str(output),
            ]
            self.assertEqual(pixai.main(args + ["--dry-run"]), 0)
            self.assertFalse(output.parent.exists())
            output.parent.write_bytes(b"existing")
            self.assertEqual(pixai.main(args + ["--run"]), 1)
            self.assertEqual(pixai.main(args[:-1] + [str(output.parent), "--run"]), 1)
            self.assertEqual(output.parent.read_bytes(), b"existing")
            self.http.assert_not_called()

            output = Path(folder) / "new" / "images"

            def check_output(method, url, **kwargs):
                self.assertEqual(method, "POST")
                self.assertTrue(output.is_dir())
                raise HTTPError(url, 400, "", {}, None)

            self.http.side_effect = check_output
            self.assertEqual(pixai.main(args[:-1] + [str(output), "--run"]), 1)
            self.http.assert_called_once()

    def test_generation_rejects_inaccessible_output_before_post(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            args = [
                "generate",
                "--model",
                "123",
                "--prompt",
                "Forest",
                "--output",
                str(output),
                "--run",
            ]
            with patch.object(pixai.os, "access", return_value=False) as access:
                self.assertEqual(pixai.main(args), 1)
            access.assert_called_once_with(output, pixai.os.W_OK | pixai.os.X_OK)
        self.http.assert_not_called()

    def test_generation_requires_key_before_creating_output(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "images"
            args = [
                "generate",
                "--model",
                "123",
                "--prompt",
                "Forest",
                "--output",
                str(output),
                "--run",
            ]
            with patch.dict(pixai.os.environ):
                pixai.os.environ.pop("PIXAI_API_KEY", None)
                self.assertEqual(pixai.main(args), 1)
            self.assertFalse(output.exists())
        self.http.assert_not_called()

    def test_resume_rejects_invalid_id(self):
        self.assertEqual(pixai.main(["resume", "../123", "--run"]), 1)
        self.http.assert_not_called()

    def test_resume_only_gets_and_keeps_existing_files(self):
        url = "https://storage.example/result"
        task = {"status": "completed", "outputs": {"mediaUrls": [url, url]}}
        with tempfile.TemporaryDirectory() as folder:
            existing = Path(folder) / "987-2.png"
            existing.write_bytes(b"existing")
            args = ["resume", "987", "--output", folder]
            self.http.side_effect = [
                response(task),
                response(b"first", "image/png"),
                response(b"second", "image/png"),
            ]
            with contextlib.redirect_stderr(io.StringIO()) as error:
                self.assertEqual(pixai.main(args + ["--run"]), 1)
            self.assertIn("resume 987 --output NEW_DIRECTORY", error.getvalue())
            self.assertEqual((Path(folder) / "987-1.png").read_bytes(), b"first")
            self.assertEqual(existing.read_bytes(), b"existing")

            self.http.side_effect = [
                response(task),
                response(b"first", "image/png"),
                response(b"second", "image/png"),
            ]
            recovered = Path(folder) / "recovered"
            self.assertEqual(pixai.main(args[:-1] + [str(recovered), "--run"]), 0)
            self.assertEqual((recovered / "987-2.png").read_bytes(), b"second")
        self.assertEqual(
            [call.args for call in self.http.call_args_list],
            [("GET", f"{pixai.BASE}/task/987"), ("GET", url), ("GET", url)] * 2,
        )
