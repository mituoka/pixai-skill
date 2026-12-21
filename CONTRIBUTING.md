# Contributing to pixai-skill

To get started, look at issues [#2](https://github.com/mituoka/pixai-skill/issues/2), [#3](https://github.com/mituoka/pixai-skill/issues/3), and [#4](https://github.com/mituoka/pixai-skill/issues/4), which are labeled `help wanted`.

- Never commit API keys or tokens. Set `PIXAI_API_KEY` only as an environment variable.
- Mock HTTP requests in tests so they never call the live PixAI API. Run the tests with `python3 -m unittest discover -s tests`.
- Use only the official PixAI REST API v2. Do not use the private GraphQL API.

## 日本語の要約

`help wanted` が付いた Issue #2〜#4 から始めてください。API キーやトークンはコミットせず、`PIXAI_API_KEY` は環境変数でのみ設定してください。テストでは HTTP 通信をモックし、実際の API は呼び出さないでください。利用するのは公式 REST API v2 のみで、非公開の GraphQL API は使わないでください。
