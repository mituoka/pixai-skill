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
