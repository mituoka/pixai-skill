"""Preview or execute the supported PixAI REST v2 workflows."""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from ipaddress import ip_address
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = "https://api.pixai.art/v2"
IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(method, url, *, headers=None, data=None):
    return build_opener(NoRedirect()).open(
        Request(url, data=data, headers=headers or {}, method=method), timeout=30
    )


def api_key():
    key = os.environ.get("PIXAI_API_KEY")
    if not key or not re.fullmatch(r"[!-~]+", key):
        raise ValueError("Set PIXAI_API_KEY in the environment.")
    return key


def api(method, path, body=None):
    headers = {"Authorization": f"Bearer {api_key()}", "Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    with request(method, BASE + path, headers=headers, data=data) as response:
        return json.load(response)


def media_url(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username is not None:
        raise ValueError("Expected an HTTPS media URL without user information.")
    return url


def identifier(value):
    if not re.fullmatch(r"[0-9]+", value):
        raise ValueError("Expected a numeric PixAI ID.")
    return value


def preview(method, path, body=None):
    item = {"method": method, "url": BASE + path if path.startswith("/") else path}
    if body is not None:
        item["body"] = body
    print(json.dumps(item, ensure_ascii=False))


def wait_for_task(task_id):
    deadline = time.monotonic() + 600
    retry_delay = 2
    while time.monotonic() < deadline:
        time.sleep(retry_delay)
        try:
            task = api("GET", f"/task/{task_id}")
        except HTTPError as error:
            if error.code not in (404, 429) and not 500 <= error.code < 600:
                raise
            retry_delay = min(retry_delay * 2, 16)
            continue
        retry_delay = 2
        status = task["status"]
        if status == "completed":
            return task
        if status in ("failed", "cancelled"):
            raise ValueError(f"Task {task_id} {status}.")
        if status not in ("waiting", "running"):
            raise ValueError(f"Unexpected status for task {task_id}.")
    raise ValueError(f"Timed out waiting for task {task_id}.")


def permitted_use(version_id):
    version = api("GET", f"/generation-model-version/{version_id}")
    if not isinstance(version, dict) or version.get("id") != version_id:
        return None
    model_id = version.get("modelId")
    if not isinstance(model_id, str) or not re.fullmatch(r"[0-9]+", model_id):
        return None
    model = api("GET", f"/generation-model/{model_id}")
    if not isinstance(model, dict) or model.get("id") != model_id:
        return None
    use = model.get("permittedUse")
    return use if use in ("COMMERCIAL", "PERSONAL") else None


def generation_record(args, body):
    version_id = body.get("modelVersionId")
    loras = [
        {"id": lora["modelId"], "weight": lora["weight"], "permittedUse": None}
        for lora in body.get("loras", [])
    ]
    model = {"versionId": version_id, "permittedUse": None}
    if args.commercial:
        if version_id is None:
            raise ValueError(
                f"Commercial check blocked {args.operation}: PixAI does not expose "
                "a verifiable model version ID for this preset or video model."
            )
        checks = {}
        for item, label, asset_id in [
            (model, "Model version", version_id),
            *((lora, "LoRA version", lora["id"]) for lora in loras),
        ]:
            if asset_id not in checks:
                try:
                    checks[asset_id] = permitted_use(asset_id)
                except (HTTPException, URLError, OSError, ValueError):
                    checks[asset_id] = None
            use = checks[asset_id]
            item["permittedUse"] = use
            print(f"{label} {asset_id}: {use or 'permittedUse unavailable'}")
        if any(use != "COMMERCIAL" for use in checks.values()):
            raise ValueError("Commercial check blocked: every asset needs COMMERCIAL.")
    if not args.run:
        return None
    prompt = body.get("prompt")
    if prompt is not None:
        # Prompts can contain pasted credentials or signed input URLs.
        prompt = re.sub(r"(?i)https?://[^\s<>]+", "[URL redacted]", prompt)
        prompt = prompt.replace(api_key(), "[redacted]")
    # Keep timezone.utc for Python 3.9 compatibility.
    timestamp = datetime.now(timezone.utc).isoformat()  # noqa: UP017
    return {
        "operation": args.operation,
        "model": model,
        "loras": loras,
        "prompt": prompt,
        "timestampUtc": timestamp,
    }


def save_media(destination, data, record):
    sidecar = destination.with_suffix(".json")
    if record is None:
        with destination.open("xb") as output:
            output.write(data)
        return

    encoded = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
    sidecar_created = False
    output = destination.open("xb")
    try:
        with output:
            with sidecar.open("x", encoding="utf-8") as metadata:
                sidecar_created = True
                metadata.write(encoded)
            output.write(data)
    except OSError:
        destination.unlink()
        if sidecar_created:
            sidecar.unlink()
        raise


def save_images(task_id, outputs, folder, record=None):
    ids = outputs.get("mediaIds", [])
    urls = list(outputs.get("mediaUrls") or [])
    if ids and (len(urls) != len(ids) or not all(urls)):
        resolved = api("GET", "/media/batch?" + urlencode({"ids": ",".join(ids)}))
        by_id = {
            item["id"]: next(
                (
                    entry["url"]
                    for entry in item.get("urls") or []
                    if entry.get("variant") == "PUBLIC" and entry.get("url")
                ),
                item.get("fileUrl"),
            )
            for item in resolved
        }
        urls = [
            (urls[index] if index < len(urls) else None) or by_id.get(media_id)
            for index, media_id in enumerate(ids)
        ]
    if not urls or not all(urls):
        raise ValueError(f"Task {task_id} is missing image URLs.")
    folder.mkdir(parents=True, exist_ok=True)
    for index, url in enumerate(urls, 1):
        with request("GET", media_url(url)) as response:
            content_type = response.headers.get_content_type()
            suffix = next(
                (ext for ext, mime in IMAGE_TYPES.items() if mime == content_type),
                None,
            )
            if suffix is None:
                raise ValueError("Unexpected image download content type.")
            data = response.read()
        destination = folder / f"{task_id}-{index}{suffix}"
        save_media(destination, data, record)
        print(destination)


def collect_task(task_id, folder=None, record=None):
    if record is not None:
        record = {**record, "taskId": task_id}
    task = wait_for_task(task_id)
    print(f"Credits consumed: {task.get('paidQuota', 'unavailable')}", flush=True)
    outputs = task.get("outputs") or {}
    if folder is None or outputs.get("videoMediaId") is not None:
        try:
            print_video_url(
                task_id, identifier(outputs["videoMediaId"]), folder, record
            )
        except (HTTPException, URLError, OSError, KeyError, TypeError, ValueError):
            if folder is not None and record is not None:
                print(
                    f"Could not save video for task {task_id}. "
                    f"Use resume {task_id} --run to recover the video URL.",
                    file=sys.stderr,
                )
            raise
        return
    try:
        save_images(task_id, outputs, folder, record)
    except (HTTPException, URLError, OSError, KeyError, TypeError, ValueError):
        print(
            "Could not save all images. Choose a different directory with "
            f"resume {task_id} --output NEW_DIRECTORY. Media may expire.",
            file=sys.stderr,
        )
        raise


def resume(args):
    task_id = identifier(args.id)
    if args.run:
        collect_task(task_id, args.output)
    else:
        preview("GET", f"/task/{task_id}")


def generate(args):
    body = {"modelVersionId": identifier(args.model), "prompt": args.prompt}
    if len(args.context_image) > 3:
        raise ValueError("Use at most three context images.")
    if args.context_image and args.lora:
        raise ValueError("PixAI forbids combining context images and LoRAs.")
    if args.context_image:
        body["contextImages"] = [identifier(value) for value in args.context_image]
    if args.lora:
        loras = []
        for version_id, value in args.lora:
            weight = float(value)
            if not 0 <= weight <= 1:
                raise ValueError("LoRA weight must be between 0 and 1.")
            loras.append({"modelId": identifier(version_id), "weight": weight})
        if len(loras) > 15:
            raise ValueError("Use at most 15 LoRAs, subject to your plan's limit.")
        body["loras"] = loras
    if args.aspect_ratio:
        body["aspectRatio"] = args.aspect_ratio
    submit_image(args, "/image/create", body)


def public_callback_url(value):
    error = "Use a public HTTPS callback URL without credentials or a fragment."
    if re.search(r"[\s\x00-\x1f\x7f\\]", value):
        raise ValueError(error)
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise ValueError(error) from None
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.fragment
        or port == 0
    ):
        raise ValueError(error)
    host = url.hostname.rstrip(".")
    if "%" in host:
        raise ValueError(error)
    try:
        address = ip_address(host)
    except ValueError:
        # A fully qualified hostname also excludes shorthand or hexadecimal IPv4 literals.
        if not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}", host
        ):
            raise ValueError(error) from None
        if host.endswith((".localhost", ".local", ".localdomain", ".internal")):
            raise ValueError(error) from None
    else:
        if not address.is_global or address.is_multicast:
            raise ValueError(error)
    return value


def submit_image(args, path, body):
    callback = getattr(args, "callback_url", None)
    if callback is not None:
        body["callbackUrl"] = public_callback_url(callback)
    record = generation_record(args, body)
    if not args.run:
        preview("POST", path, body)
        preview("GET", "/task/{id}")
        return
    api_key()
    try:
        args.output.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise ValueError(
            "Could not prepare the output directory. Check --output."
        ) from None
    if not os.access(args.output, os.W_OK | os.X_OK):
        raise ValueError("Cannot write to the output directory. Check --output.")
    try:
        task_id = identifier(api("POST", path, body)["id"])
    except HTTPError as error:
        if error.code == 403:
            failure = json.load(error)
            if failure.get("code") == "WAITING_NUM_EXCEEDED":
                raise ValueError("PixAI queue is full (10 waiting tasks).") from None
        raise
    print(f"Task {task_id}", flush=True)
    collect_task(task_id, args.output, record)


def strength(value, step):
    try:
        number = Decimal(value)
        if number.is_finite() and 0 <= number <= 1 and number % step == 0:
            return float(number)
    except InvalidOperation:
        pass
    raise ValueError(f"Strength must be between 0 and 1 in steps of {step}.")


def toolbox(args):
    if args.model not in ("2084181602237314823", "2088487252071792482"):
        raise ValueError("Toolbox requires Tsubaki 3.5 or Tsubaki 3.5 Flash.")
    try:
        values = json.loads(args.values)
    except json.JSONDecodeError:
        raise ValueError("--values must be a JSON object.") from None
    if not isinstance(values, dict) or "" in values:
        raise ValueError("--values must be a JSON object.")
    for choice in values.values():
        if not isinstance(choice, dict) or len(choice) != 1:
            raise ValueError(
                "Each Toolbox value needs one option, color or text field."
            )
        kind, value = next(iter(choice.items()))
        if kind not in ("option", "color", "text") or not isinstance(value, str):
            raise ValueError(
                "Each Toolbox value needs one option, color or text string."
            )
        if kind == "color" and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError("Toolbox colors must use #RRGGBB.")
    edit = {
        "key": args.tool,
        "mode": args.mode,
        "values": values,
        "subject": identifier(args.subject),
    }
    reference_mode = (
        args.tool in ("outfit-swap", "pose-tweaks") and args.mode == "reference"
    )
    if reference_mode != (args.reference is not None):
        raise ValueError("--reference is required for reference mode only.")
    if reference_mode:
        edit["reference"] = identifier(args.reference)
    if args.strength is not None:
        if args.tool != "outfit-swap":
            raise ValueError("Only outfit-swap supports --strength.")
        edit["strength"] = strength(args.strength, Decimal("0.05"))
    submit_image(
        args,
        "/image/create",
        {"modelVersionId": args.model, "prompt": "Toolbox edit", "toolbox": edit},
    )


def edit_image(args):
    if len(args.prompt) > 10000:
        raise ValueError("Use a prompt of at most 10000 characters.")
    body = {
        "modelPreset": "v1",
        "fillType": "outpaint" if args.operation == "outpaint" else "inpaint",
        "baseImageMediaId": identifier(args.base_image),
        "prompt": args.prompt,
    }
    if args.strength is not None:
        body["strength"] = strength(args.strength, Decimal("0.01"))
    if args.operation != "redraw":
        body["maskMediaId"] = identifier(args.mask)
        body["maskedImageMediaId"] = identifier(args.masked_image)
        if args.seed is not None:
            body["seed"] = args.seed
        if args.prompt_helper is not None:
            body["promptHelper"] = args.prompt_helper
    if args.sdedit_preset is not None:
        if not 1 <= len(args.sdedit_preset) <= 64:
            raise ValueError("Use an SDEdit preset name of 1 to 64 characters.")
        body["sdeditPreset"] = args.sdedit_preset
    tuning = {
        "spectralScale": args.spectral_scale,
        "hfsBlurSigma": args.hfs_blur_sigma,
        "hfsEnd": args.hfs_end,
        "colorCorrection": args.color_correction,
    }
    tuning = {key: value for key, value in tuning.items() if value is not None}
    for key, value in tuning.items():
        if not 0 <= value <= (32 if key == "hfsBlurSigma" else 1):
            raise ValueError(f"Invalid SDEdit value for {key}.")
    if tuning:
        body["sdedit"] = tuning
    submit_image(args, "/gen-task/inpaint", body)


def upload(args):
    audio = args.operation == "upload-audio"
    suffix = args.file.suffix.lower()
    if audio:
        mime = {".mp3": "audio/mpeg", ".wav": "audio/wav"}.get(suffix)
        if mime is None:
            raise ValueError("Use a WAV or MP3 input.")
    else:
        mime = IMAGE_TYPES.get(suffix)
        if mime is None:
            raise ValueError("Use a PNG, JPEG or WebP input.")
    path = "/media/audio" if audio else "/media/image"
    options = {"isEphemeral": True}
    registration = {} if audio else options
    if not args.run:
        preview("POST", f"{path}/upload-url", options)
        print(
            json.dumps(
                {
                    "method": "PUT",
                    "url": "{uploadUrl}",
                    "file": str(args.file),
                    "headers": {"Content-Type": mime},
                }
            )
        )
        preview(
            "POST", f"{path}/register", dict(registration, externalId="{externalId}")
        )
        return
    if audio:
        limit = 15 * 1024 * 1024
        with args.file.open("rb") as source:
            data = source.read(limit)
        if len(data) >= limit:
            raise ValueError("Audio clips must be under 15 MiB.")
    else:
        data = args.file.read_bytes()
    target = api("POST", f"{path}/upload-url", options)
    with request(
        "PUT", media_url(target["uploadUrl"]), headers={"Content-Type": mime}, data=data
    ):
        pass
    media = api(
        "POST", f"{path}/register", dict(registration, externalId=target["externalId"])
    )
    print(media["id"])


FRAME_MODELS = ("tbkv1.0.1", "tbkv1.0")
REFERENCE_LIMITS = {
    "tbkv1.0.1": (6, 0, 3, 5, 15),
    "tbkv1.0": (6, 0, 3, 5, 15),
    "v4.0": (9, 3, 3, 4, 15),
    "v4.0.1": (9, 3, 3, 4, 15),
    "v4.0.3": (30, 10, 10, 4, 30),
    "v3.3": (7, 0, 0, 3, 16),
}


def video(args):
    fields = {
        "model": args.model,
        "prompt": args.prompt,
        "duration": args.duration,
        "mode": args.mode,
        "generateAudio": args.generate_audio,
        "audioLanguage": args.audio_language,
    }
    if args.operation == "frame-video":
        fields["firstFrameMediaId"] = identifier(args.first_frame)
        if args.last_frame is not None:
            fields["lastFrameMediaId"] = identifier(args.last_frame)
        minimum, maximum = 5, 15
    else:
        images, videos, audio, minimum, maximum = REFERENCE_LIMITS[args.model]
        if not (args.image or args.video or (args.model == "v4.0.3" and args.audio)):
            raise ValueError(
                "Supply at least one reference supported by the video model."
            )
        for kind, ids, limit in (
            ("Image", args.image, images),
            ("Video", args.video, videos),
            ("Audio", args.audio, audio),
        ):
            if len(ids) > limit:
                raise ValueError(
                    f"{args.model} accepts up to {limit} {kind.lower()} references."
                )
            if ids:
                fields[f"reference{kind}MediaIds"] = [
                    identifier(value) for value in ids
                ]
        if args.model.startswith("v4.0") and args.ratio in ("2:3", "3:2"):
            raise ValueError(f"{args.model} does not support that aspect ratio.")
        if args.model == "v4.0.3" and args.mode == "professional":
            raise ValueError("v4.0.3 does not support professional mode.")
        fields["ratio"] = args.ratio
    if args.duration is not None and not minimum <= args.duration <= maximum:
        raise ValueError(f"Duration must be between {minimum} and {maximum} seconds.")
    body = {key: value for key, value in fields.items() if value is not None}
    path = f"/{args.operation}/create"
    record = generation_record(args, body)
    if not args.run:
        print("Video generation can consume substantial credits.", file=sys.stderr)
        preview("POST", path, body)
        preview("GET", "/task/{id}")
        preview("GET", "/media/batch?ids={videoMediaId}")
        return
    if args.output is not None:
        args.output.mkdir(parents=True, exist_ok=True)
    task_id = identifier(api("POST", path, body)["id"])
    print(f"Task {task_id}", flush=True)
    collect_task(task_id, args.output, record)


def print_video_url(task_id, media_id, folder=None, record=None):
    media = api("GET", "/media/batch?" + urlencode({"ids": media_id}))
    for item in media:
        if item["id"] == media_id and item.get("fileUrl"):
            url = media_url(item["fileUrl"])
            if folder is not None and record is not None:
                with request("GET", url) as response:
                    if response.headers.get_content_type() != "video/mp4":
                        raise ValueError("Unexpected video download content type.")
                    data = response.read()
                destination = folder / f"{task_id}-1.mp4"
                save_media(destination, data, record)
                print(destination)
            else:
                print(url)
            return
    raise ValueError(f"Task {task_id} is missing a video URL.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_subparsers(dest="operation", required=True)
    search = operations.add_parser("search")
    search.add_argument("--type", choices=("ALL", "MODEL", "LORA"), default="ALL")
    search.add_argument("--keyword")
    search.add_argument("--lora-base-model-types")
    search.add_argument("--permitted-use", choices=("COMMERCIAL", "PERSONAL"))
    search.add_argument("--offset", type=int)
    for operation in ("version", "sizes", "capabilities"):
        operations.add_parser(operation).add_argument("id")
    creation = operations.add_parser("generate")
    creation.add_argument("--model", required=True)
    creation.add_argument("--prompt", required=True)
    creation.add_argument(
        "--lora", nargs=2, action="append", default=[], metavar=("VERSION_ID", "WEIGHT")
    )
    creation.add_argument("--context-image", action="append", default=[])
    creation.add_argument(
        "--aspect-ratio",
        choices=(
            "1:1",
            "2:3",
            "3:2",
            "3:4",
            "4:3",
            "3:5",
            "5:3",
            "9:16",
            "16:9",
            "1:3",
            "3:1",
        ),
    )
    creation.add_argument("--output", type=Path, default=Path("output"))
    operations.add_parser("palettes").add_argument("--lang")
    editing = operations.add_parser("toolbox")
    editing.add_argument(
        "tool",
        choices=("outfit-swap", "appearance", "expression", "pose-tweaks", "restyle"),
    )
    editing.add_argument("--model", required=True)
    editing.add_argument("--mode", required=True)
    editing.add_argument("--subject", required=True)
    editing.add_argument("--reference")
    editing.add_argument(
        "--values", default="{}", help="Toolbox choices as a JSON object"
    )
    editing.add_argument("--strength")
    operations.add_parser("inpaint-constraints").add_argument(
        "--model-preset", default="v1"
    )
    for operation in ("redraw", "inpaint", "outpaint"):
        command = operations.add_parser(operation)
        command.add_argument("--base-image", required=True)
        command.add_argument("--prompt", required=operation == "redraw", default="")
        command.add_argument("--strength", required=operation == "redraw")
        command.add_argument("--sdedit-preset")
        command.add_argument("--spectral-scale", type=float)
        command.add_argument("--hfs-blur-sigma", type=float)
        command.add_argument("--hfs-end", type=float)
        command.add_argument(
            "--color-correction", action=argparse.BooleanOptionalAction
        )
        if operation != "redraw":
            command.add_argument("--mask", required=True)
            command.add_argument("--masked-image", required=True)
            command.add_argument("--seed", type=int)
            command.add_argument(
                "--prompt-helper", choices=("enable", "disable", "low", "medium")
            )
        command.add_argument("--output", type=Path, default=Path("output"))
    editing.add_argument("--output", type=Path, default=Path("output"))
    for command in (creation, editing):
        command.add_argument(
            "--callback-url", help="public HTTPS webhook URL for task updates"
        )
    recovery = operations.add_parser("resume")
    recovery.add_argument("id")
    recovery.add_argument("--output", type=Path, default=Path("output"))
    operations.add_parser("upload").add_argument("file", type=Path)
    operations.add_parser("upload-audio").add_argument("file", type=Path)
    operations.add_parser("media-info").add_argument("id")
    frame = operations.add_parser("frame-video")
    frame.add_argument("--model", choices=FRAME_MODELS, required=True)
    frame.add_argument("--first-frame", required=True)
    frame.add_argument("--last-frame")
    reference = operations.add_parser("reference-video")
    reference.add_argument("--model", choices=REFERENCE_LIMITS, required=True)
    for kind in ("image", "video", "audio"):
        reference.add_argument(f"--{kind}", action="append", default=[])
    reference.add_argument(
        "--ratio",
        choices=("adaptive", "1:1", "2:3", "3:2", "3:4", "4:3", "9:16", "16:9", "21:9"),
    )
    for command in (frame, reference):
        command.add_argument("--prompt")
        command.add_argument("--duration", type=int)
        command.add_argument("--mode", choices=("basic", "professional"))
        command.add_argument("--generate-audio", action=argparse.BooleanOptionalAction)
        command.add_argument(
            "--audio-language",
            choices=("none", "chinese", "english", "japanese", "korean"),
        )
    for command in (frame, reference):
        command.add_argument("--output", type=Path, help="save video to this directory")
    for operation in (
        "generate",
        "toolbox",
        "redraw",
        "inpaint",
        "outpaint",
        "frame-video",
        "reference-video",
    ):
        operations.choices[operation].add_argument(
            "--commercial", action="store_true", help="verify commercial model use"
        )
    for command in operations.choices.values():
        mode = command.add_mutually_exclusive_group()
        mode.add_argument("--run", action="store_true", help="send the requests")
        mode.add_argument("--dry-run", action="store_true", help="preview (default)")
    args = parser.parse_args(argv)
    try:
        if args.operation == "generate":
            generate(args)
        elif args.operation == "toolbox":
            toolbox(args)
        elif args.operation in ("redraw", "inpaint", "outpaint"):
            edit_image(args)
        elif args.operation == "resume":
            resume(args)
        elif args.operation in ("frame-video", "reference-video"):
            video(args)
        elif args.operation in ("upload", "upload-audio"):
            upload(args)
        else:
            if args.operation == "search":
                filters = {
                    "usageType": args.type,
                    "keyword": args.keyword,
                    "loraBaseModelTypes": args.lora_base_model_types,
                    "permittedUse": args.permitted_use,
                    "offset": args.offset,
                }
                path = "/generation-model/search?" + urlencode(
                    {key: value for key, value in filters.items() if value is not None}
                )
            elif args.operation == "media-info":
                path = f"/media/{identifier(args.id)}/info"
            elif args.operation == "version":
                path = f"/generation-model-version/{identifier(args.id)}"
            elif args.operation == "inpaint-constraints":
                path = "/gen-task/inpaint/constraints?" + urlencode(
                    {"modelPreset": args.model_preset}
                )
            elif args.operation == "palettes":
                path = "/color-palettes/presets"
                if args.lang is not None:
                    path += "?" + urlencode({"lang": args.lang})
            elif args.operation == "capabilities":
                path = f"/generation-model/{identifier(args.id)}/capabilities"
            else:
                path = f"/generation-model/{identifier(args.id)}/size-config"
            if args.run:
                print(json.dumps(api("GET", path), ensure_ascii=False, indent=2))
            else:
                preview("GET", path)
    except HTTPError as error:
        print(f"HTTP {error.code}", file=sys.stderr)
        return 1
    except (HTTPException, URLError, OSError):
        print("Network or file operation failed.", file=sys.stderr)
        return 1
    except (KeyError, TypeError, json.JSONDecodeError):
        print("Unexpected PixAI response.", file=sys.stderr)
        return 1
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
