# pixai-skill

PixAI 公式 REST API v2 を使う Claude Code 用の非公式スキルです。モデル・LoRA の検索と確認、参照画像のアップロード、画像生成とローカル保存に対応します。PixAI との提携はありません。

`skills/pixai` をプロジェクトの `.claude/skills/` にコピーしてください。Python 3.9 以降で動きます。実行するには PixAI メンバーシップに加入し、[API 設定](https://pixai.art/profile/edit/api)でキーを発行して環境変数 `PIXAI_API_KEY` に設定してください。既定では送信内容を表示します。`--run` で実際に通信し、画像生成にはクレジットを消費します。

An unofficial Claude Code skill for the PixAI REST API v2. It searches models and LoRAs, uploads reference images, and generates and saves images. It has no affiliation with PixAI.

Copy `skills/pixai` into your project's `.claude/skills/` directory and use Python 3.9 or later. For live requests, join a PixAI membership, issue a key in [API settings](https://pixai.art/profile/edit/api), and set `PIXAI_API_KEY` in your environment. Commands preview requests by default. `--run` makes live requests, and image generation consumes credits.

```sh
python3 skills/pixai/scripts/pixai.py search --type LORA --keyword watercolor --dry-run
python3 skills/pixai/scripts/pixai.py upload reference.png --dry-run
python3 skills/pixai/scripts/pixai.py generate --model 123 --prompt "A watercolor landscape" --dry-run
```

[PixAI API docs](https://platform.pixai.art/llms.txt) · [MIT License](LICENSE)

See the [contributing guide](CONTRIBUTING.md) to get started.

### Image editing and presets

Use `toolbox TOOL --model VERSION_ID --mode MODE --subject MEDIA_ID --values JSON`
for `outfit-swap`, `appearance`, `expression`, `pose-tweaks`, or `restyle`.
Toolbox requires Tsubaki 3.5 or Tsubaki 3.5 Flash. Run `capabilities VERSION_ID --run`
to see the current modes and choices. For example, use `--mode default --values
'{"expression":{"option":"smile"}}'` with `expression`. Outfit and pose reference
modes use `--reference MEDIA_ID`. Outfit swap also accepts `--strength`.

Use `redraw --base-image MEDIA_ID --prompt TEXT --strength 0.50` to redraw a
whole image. Add `--sdedit-preset NAME` or see `redraw --help` for fine-tuning options.
Use `palettes --lang ja --run` to list the official color palettes.
Commands preview by default. Add `--run` to send the requests.

Use `inpaint` or `outpaint` with `--base-image ID --mask ID --masked-image ID`.
Upload the images first. The mask is white where PixAI edits and black where it
preserves the image. Paint the white area gray (`#808080`) in the masked image.
For outpaint, place the original on a larger white canvas and mask the extension.
Use `inpaint-constraints --run` to check the model's limits before preparing images.

### Video and audio

- Use `frame-video --model tbkv1.0.1 --first-frame MEDIA_ID` to animate an
  image. Add `--last-frame MEDIA_ID` to set the final frame.
- Use `reference-video --model MODEL --image MEDIA_ID` for reference-guided
  video. Repeat `--image`, `--video`, or `--audio` as supported by the model.
  Use existing media IDs for video references.
- Use `upload-audio FILE` for MP3 or WAV clips under 15 MiB. Pass the returned
  media ID to `--audio`. Use `media-info ID --run` to inspect reference media.

Video previews flag credit costs. A video command with `--run` waits for
completion and prints the resulting video URL. If the wait times out, use
`resume TASK_ID --run` with the printed task ID to recover the URL.

### Task webhooks

Add `--callback-url https://your-server.example/webhook` to `generate` or
`toolbox` to have PixAI POST task updates to your existing public HTTPS endpoint.
The CLI previews the callback and still polls for results when run.
