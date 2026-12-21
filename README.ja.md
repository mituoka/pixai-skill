# pixai-skill

[English](README.md)

Claude Code から PixAI REST API v2 を使って、画像の生成・編集、動画生成、モデルや LoRA の検索ができます。

## インストール

Claude Code、Git、Python 3.9 以降が必要です。CLI は Python の標準ライブラリで動作します。

スキルを使いたい Claude Code プロジェクトのルートで実行します。

```sh
git clone https://github.com/mituoka/pixai-skill.git
mkdir -p .claude/skills
cp -R pixai-skill/skills/pixai .claude/skills/
```

## API キーを用意する

通常のプレビューは API キーなしで使えます。個人で実行するには PixAI メンバーシップに加入し、[PixAI の API 設定](https://pixai.art/profile/edit/api)でキーを発行します。法人利用については [PixAI の API 利用ガイド](https://platform.pixai.art/en/docs/quick-start/enroll-in-api)を参照してください。

CLI を使う、または Claude Code を起動するターミナルで環境変数 `PIXAI_API_KEY` を設定します。Bash や Zsh では、以下のプレースホルダーを発行したキーに置き換えて実行できます。

```sh
export PIXAI_API_KEY='YOUR_PIXAI_API_KEY'
```

## 最初の 1 枚を作る

プロジェクトのルートで、[PixAI の初回リクエストガイド](https://platform.pixai.art/en/docs/quick-start/first-api-call)に掲載されているモデルのバージョン ID を使い、送信内容をプレビューします。

```sh
python3 .claude/skills/pixai/scripts/pixai.py generate --model 2024383379556065549 --prompt "A watercolor landscape" --dry-run
```

送信内容を確認し、クレジットを使って生成する場合は `--run` で実行します。

```sh
python3 .claude/skills/pixai/scripts/pixai.py generate --model 2024383379556065549 --prompt "A watercolor landscape" --run
```

CLI はタスク ID を表示して完了を待ち、既定では `output/` に画像を保存します。保存先は `--output` で変更できます。待機がタイムアウトしたら、`resume` に渡すためにタスク ID を控えてください。

別のモデルを使う場合は、`search` に `--type MODEL` を指定し、API の応答から `latestAvailableVersionId` を取得します。対応サイズは `sizes` で確認できます。

## コマンド一覧

| コマンド | できること |
| --- | --- |
| `search` | モデルや LoRA をキーワードで検索し、LoRA のベースモデルや利用条件で絞り込む。 |
| `version` | モデルのバージョン ID から詳細を表示する。 |
| `sizes` | 指定したモデルバージョンで利用できる画像サイズを表示する。 |
| `capabilities` | 指定したモデルバージョンの Toolbox のモードと選択肢を調べる。 |
| `generate` | プロンプトから画像を生成・保存する。LoRA または参照画像を指定できる。 |
| `palettes` | PixAI のカラーパレットを表示する。表示言語も指定できる。 |
| `toolbox` | Tsubaki 3.5 または 3.5 Flash で服装、外見、表情、ポーズ、スタイルを変更する。 |
| `inpaint-constraints` | 部分編集用の画像を準備する際の制約を調べる。 |
| `redraw` | プロンプトと強度を指定して画像全体を描き直す。 |
| `inpaint` | 元画像、マスク、マスク適用済み画像の ID を指定して部分編集する。 |
| `outpaint` | 元画像、マスク、マスク適用済み画像の ID を指定して画像を拡張する。 |
| `resume` | 既存タスクの ID から画像を保存するか、動画 URL を表示する。 |
| `upload` | PNG、JPEG、WebP の参照画像をアップロードし、メディア ID を取得する。 |
| `upload-audio` | 15 MiB 未満の MP3 または WAV をアップロードし、メディア ID を取得する。 |
| `media-info` | メディア ID から詳細を確認する。 |
| `frame-video` | 開始フレームと、必要に応じて終了フレームを指定して動画を生成し、URL を表示する。 |
| `reference-video` | モデルが対応する画像・動画・音声のメディア ID を参照して動画を生成し、URL を表示する。 |

各コマンド名の後に `--help` を付けるとオプションを確認できます。編集や参照画像の使い方は [スキルの説明](skills/pixai/SKILL.md)を参照してください。

## 安全性と外部通信

- すべてのコマンドは既定でプレビューになります。通常のプレビューは外部通信を行いません。商用プレビューは下記のライセンス確認のみ行います。Claude Code では、スキルは実行前にユーザーの承認を求め、参照画像の送信と生成クレジットの消費はそれぞれ確認します。
- CLI は環境変数 `PIXAI_API_KEY` からのみキーを読み込み、PixAI REST API の `https://api.pixai.art/v2` に送信します。キーはソースファイルやコミットに含めないでください。
- アップロードと生成画像のダウンロードでは、PixAI が返す HTTPS のメディア URL にも通信します。`generate` や `toolbox` に `--callback-url` を指定すると、PixAI が指定された公開 HTTPS エンドポイントへタスクの更新を送信します。

## 非公式プロジェクト

PixAI との提携はありません。[PixAI 公式 REST API](https://platform.pixai.art/en/docs)を利用したコミュニティプロジェクトです。

## コントリビュート

[コントリビューションガイド](CONTRIBUTING.md)を参照してください。

## ライセンス

[MIT](LICENSE)

## 商用利用

`--commercial` を付けると、指定したモデルのバージョンとすべての LoRA の利用条件を確認します。プレビューでも確認結果を表示します。確認には API キーが必要で、読み取り専用の GET は生成クレジットを消費しません。`--run` で生成を送信するのは、すべてが `COMMERCIAL` の場合だけです。Redraw・Inpaint・Outpaint・動画は、プリセットやモデル名から Model Market のバージョン ID を確認できないため、商用モードでは送信を止めます。

保存した生成物の横には、操作名、UTC 日時、タスク ID、プロンプト、モデルのバージョン、LoRA の ID と重みを同名の `.json` に記録します。商用確認を行わなかった場合の利用条件など、取得できない値は `null` です。動画と記録を保存するには `--run --output DIRECTORY` を指定します。

- PixAI の規約上、生成物の権利は利用者に帰属します。PixAI 公式モデルは承認された利用者が商用利用できます。コミュニティのモデルや LoRA は、`permittedUse` と個別のライセンスの両方を確認してください。[著作権と関連する権利](https://platform.pixai.art/en/docs/about/copyright)、[モデル検索](https://platform.pixai.art/en/docs/api-v2/model/searchGenerationModels)
- PixAI を利用できるのは 18 歳以上です。未成年の性的表現や実写風のセンシティブ表現の生成は禁止されています。[利用規約](https://pixai.art/terms)、[コンテンツガイドライン](https://blog.pixai.art/ja/content-guidelines-ja-2/)

この説明は法的助言ではありません。
