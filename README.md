# pixai-skill

[日本語](README.ja.md)

Generate and edit images, create videos, and find models and LoRAs in Claude Code with the PixAI REST API v2.

## Install

You’ll need Claude Code, Git, and Python 3.9 or later. The CLI uses Python’s standard library.

Run these commands from the root of the Claude Code project where you want to use the skill.

```sh
git clone https://github.com/mituoka/pixai-skill.git
mkdir -p .claude/skills
cp -R pixai-skill/skills/pixai .claude/skills/
```

## Set your API key

Ordinary previews work without an API key. For live requests, individual users need a PixAI membership and can create a key in [PixAI API settings](https://pixai.art/profile/edit/api). See [PixAI’s API access guide](https://platform.pixai.art/en/docs/quick-start/enroll-in-api) for business access.

Set `PIXAI_API_KEY` in the environment of the terminal where you run the CLI or launch Claude Code. In Bash or Zsh, you can use the command below with your key in place of the placeholder.

```sh
export PIXAI_API_KEY='YOUR_PIXAI_API_KEY'
```

## Generate your first image

From your project root, preview a request using the model version from [PixAI’s first API call guide](https://platform.pixai.art/en/docs/quick-start/first-api-call).

```sh
python3 .claude/skills/pixai/scripts/pixai.py generate --model 2024383379556065549 --prompt "A watercolor landscape" --dry-run
```

Check the request shown in the preview. When you’re ready to spend PixAI credits, send it with `--run`.

```sh
python3 .claude/skills/pixai/scripts/pixai.py generate --model 2024383379556065549 --prompt "A watercolor landscape" --run
```

The CLI prints the task ID, waits for the result, and saves the image under `output/` by default. Use `--output` to choose another directory. If the wait times out, keep the task ID for `resume`.

To choose a different model, use `search` with `--type MODEL` and take `latestAvailableVersionId` from the live response. Use `sizes` to check the available sizes for that version.

## Commands

| Command | What it does |
| --- | --- |
| `search` | Find models or LoRAs by keyword, with filters for LoRA base models and permitted use. |
| `version` | Show details for a model version ID. |
| `sizes` | List the image sizes available for a model version. |
| `capabilities` | Look up a model version’s Toolbox modes and choices. |
| `generate` | Generate and save images from a prompt, with optional LoRAs or reference images. |
| `palettes` | List PixAI color palettes, optionally by language. |
| `toolbox` | Edit outfits, appearance, expression, pose, or style with Tsubaki 3.5 or 3.5 Flash. |
| `inpaint-constraints` | Look up limits for preparing inpainting inputs. |
| `redraw` | Redraw an entire image with a prompt and strength setting. |
| `inpaint` | Edit a masked area using the base image, mask, and masked image IDs. |
| `outpaint` | Extend an image using the base image, mask, and masked image IDs. |
| `resume` | Retrieve an existing task by ID and save its images or print its video URL. |
| `upload` | Upload a PNG, JPEG, or WebP reference and obtain a media ID. |
| `upload-audio` | Upload an MP3 or WAV clip under 15 MiB and obtain a media ID. |
| `media-info` | Inspect media by ID. |
| `frame-video` | Animate a first frame, optionally with a final frame, and print the video URL. |
| `reference-video` | Generate a video from image, video, or audio media IDs supported by the selected model and print the video URL. |

Pass `--help` after a command name for its options. See the [skill instructions](skills/pixai/SKILL.md) for editing and reference workflows.

## Safety and network access

- Every command previews by default. Ordinary previews make no network requests. Commercial previews only make the license lookups described below. In Claude Code, the skill asks for authorization before live requests, with separate approval for sending reference images and spending generation credits.
- The CLI reads `PIXAI_API_KEY` only from the environment and sends it to the PixAI REST API at `https://api.pixai.art/v2`. Keep the key out of source files and commits.
- Live uploads and image downloads also contact the HTTPS media URLs returned by PixAI. If you supply `--callback-url` to `generate` or `toolbox`, PixAI sends task updates to that public HTTPS endpoint.

## Unofficial project

This community project is independent of PixAI and uses the [official PixAI REST API](https://platform.pixai.art/en/docs).

## Contributing

See the [contributing guide](CONTRIBUTING.md).

## License

[MIT](LICENSE)

## Commercial use

Add `--commercial` to check the chosen model version and all LoRAs. The preview shows each result using read-only API requests that require an API key and consume no generation credits. With `--run`, the CLI submits a generation only when every lookup returns `COMMERCIAL`. Redraw, inpaint, outpaint, and video use presets or model names without a verifiable Model Market version ID, so commercial mode blocks those requests.

Saved generations have a same-stem `.json` record with the operation, UTC timestamp, task ID, prompt, model version, and LoRA IDs and weights. Unavailable values, including usage permissions without a commercial lookup, are recorded as `null`. To save a video and its record, use `--run --output DIRECTORY`.

- Under PixAI's terms, users retain rights to their generations. Approved users may use official PixAI models commercially. For community models and LoRAs, check both `permittedUse` and each asset's individual license. [Copyright and related rights](https://platform.pixai.art/en/docs/about/copyright), [Model search](https://platform.pixai.art/en/docs/api-v2/model/searchGenerationModels)
- PixAI requires users to be 18 or older. Its content guidelines prohibit generating sexual depictions of minors and photorealistic sensitive content. [Terms of Service](https://pixai.art/terms), [Content Guidelines](https://blog.pixai.art/en/content-guidelines/)

This information is not legal advice.
