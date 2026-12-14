[English](llm_compatibility.md) | [한국어](llm_compatibility.ko.md) | [日本語](llm_compatibility.ja.md)

# LLM 互換性のテスト記録

これは **Efantas で実際に実行した検査の記録**で、一般的なモデル性能ランキングではありません。記録元は `llm_verify.py` が出力する `deploy/pc_tools/llm_verified.json` です。表の確認日以降に、モデルの提供状況、価格、リビジョン、設定が変わる場合があります。

**記録の基準:** 測定の最終更新は **2026-10-12** で、**クラウド設定20件・ローカルモデル15件**を含みます。**2026-10-23** に公開表を内部生成表・保存済み JSON と照合しました。この文書更新でモデル・API の新規呼出しは行っていません。

## 結果の読み方

| 評価 | 意味 |
|---|---|
| 互換性確認済み | 解釈が 14/15 以上で、すべての互換性検査に合格しました |
| 利用可能（一部失敗） | 利用できますが、一部の検査に失敗しました |
| 非推奨 | このアプリのテスト対象作業に十分な結果を得られませんでした |
| 失敗（接続・形式） | 接続または応答形式に問題がありました |

解釈の検査では `tasks/eval_interpret.py` で 15 件の自然言語タスクリクエストを試します。互換性の検査では、実際の運用で使う `llm_compat.py` の経路で、クエリのコンパイル、アラームの報告、ログチャット、定期要約、モデル選択を確認します。ローカルモデルはデバイス内の警報検査も実行します。同じモデルでもリビジョンや設定によって 1～2 件の結果が変わる場合があります。

## プロバイダーの設定

`.env` の `LLM_PROVIDER` を `openai`、`gemini`、`anthropic` のいずれかに設定してください。モデル変数がない場合の記録上の既定値は、それぞれ `gpt-6-luna`、`gemini-3.8-flash`、`claude-haiku-5-5` です。3 社とも OpenAI 互換の Chat Completions リクエスト経路を使い、`llm_router.adapt_body` がプロバイダーごとの差異を処理します。

## 外部 API の結果

費用は **記録時点の解釈 1 件当たりの推定値**で、現在の価格案内ではありません。平均は解釈の平均時間です。以下の表を展開して検査記録を比較してください。

<details>
<summary>外部 API の測定表を表示</summary>

| 提供元 | モデル | 設定 | 解釈 (15) | 平均 | 互換性 | 費用/件 | 評価 | 確認日 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| anthropic | `claude-haiku-5-5` | - | 15/15 | 3.4s | 13/13 | $0.00149 | 互換性確認済み | 2026-10-12 |
| anthropic | `claude-opus-5-5` | - | 15/15 | 4.0s | 13/13 | $0.02039 | 互換性確認済み | 2026-10-09 |
| anthropic | `claude-sonnet-4-6` | - | 15/15 | 5.2s | 13/13 | $0.01430 | 互換性確認済み | 2026-10-09 |
| anthropic | `claude-sonnet-5-5` | - | 15/15 | 2.6s | 13/13 | $0.00978 | 互換性確認済み | 2026-10-09 |
| gemini | `gemini-3.1-pro-preview` | 推論 low | 15/15 | 5.8s | 13/13 | $0.01073 | 互換性確認済み | 2026-10-09 |
| gemini | `gemini-3.5-flash` | 推論 low | 15/15 | 2.0s | 13/13 | $0.00582 | 互換性確認済み | 2026-10-09 |
| gemini | `gemini-3.6-flash` | 推論 low | 15/15 | 2.1s | 13/13 | $0.00551 | 互換性確認済み | 2026-10-12 |
| gemini | `gemini-3.7-flash` | 推論 low | 15/15 | 3.0s | 13/13 | $0.00242 | 互換性確認済み | 2026-10-09 |
| gemini | `gemini-3.8-flash` | 推論 low | 15/15 | 3.1s | 13/13 | $0.00246 | 互換性確認済み | 2026-10-09 |
| gemini | `gemini-3.8-flash` | 推論 none | 15/15 | 3.2s | 13/13 | $0.00254 | 互換性確認済み | 2026-10-09 |
| openai | `gpt-5.4-mini` | - | 15/15 | 1.3s | 13/13 | $0.00117 | 互換性確認済み | 2026-10-09 |
| openai | `gpt-5.5` | - | 15/15 | 3.6s | 13/13 | $0.01104 | 互換性確認済み | 2026-10-09 |
| openai | `gpt-5.6-luna` | - | 15/15 | 3.3s | 13/13 | $0.00049 | 互換性確認済み | 2026-10-12 |
| openai | `gpt-6-luna` | - | 15/15 | 2.9s | 13/13 | $0.00019 | 互換性確認済み | 2026-10-12 |
| gemini | `gemini-3.1-flash-lite` | 推論 low | 14/15 | 2.1s | 13/13 | $0.00125 | 互換性確認済み | 2026-10-09 |
| gemini | `gemini-3.5-flash-lite` | 推論 low | 14/15 | 1.6s | 13/13 | $0.00154 | 互換性確認済み | 2026-10-12 |
| gemini | `gemini-3-flash-preview` | 推論 low | 15/15 | 2.3s | 12/13 (summary 0/1) | $0.00194 | 利用可能（一部失敗） | 2026-10-09 |
| openai | `gpt-5-mini` | - | 14/15 | 5.1s | 12/13 (report 2/3) | $0.00158 | 利用可能（一部失敗） | 2026-10-09 |
| openai | `gpt-5.4-nano` | - | 13/15 | 1.8s | 13/13 | $0.00040 | 利用可能（一部失敗） | 2026-10-09 |
| gemini | `gemini-2.5-flash` | 推論 low | 0/15 | 0.4s | 0/13 (query_compile 0/5, report 0/3, server_chat 0/2, summary 0/1, model_pick 0/2) — HTTPError: HTTP 404: This model models/gemini-2.5-flash is no longer available to new user | $0.00000 | 失敗（接続・形式） | 2026-10-09 |

</details>

## ローカルモデル（llama.cpp）

<details>
<summary>ローカル測定表を表示</summary>

| モデル | ファイル | ライセンス | 解釈 (15) | 平均 | 互換性 | 速度 | GPU メモリー | 評価 | 確認日 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Gemma 4 12B (QAT) | `google/gemma-4-12B-it-qat-q4_0-gguf` | apache-2.0 | 15/15 | 2.8s | 14/14 | 92.2 tok/s | 7.7GB | 互換性確認済み | 2026-10-09 |
| Ministral 3 14B | `mistralai/Ministral-3-14B-Instruct-2512-GGUF` | apache-2.0 | 15/15 | 3.2s | 14/14 | 88.8 tok/s | 9.2GB | 互換性確認済み | 2026-10-09 |
| Qwen3 14B | `Qwen/Qwen3-14B-GGUF` | apache-2.0 | 15/15 | 2.3s | 14/14 | 84.3 tok/s | 9.8GB | 互換性確認済み | 2026-10-09 |
| Qwen3.5 9B | `unsloth/Qwen3.5-9B-GGUF` | apache-2.0 | 15/15 | 1.4s | 14/14 | 129.6 tok/s | 5.6GB | 互換性確認済み | 2026-10-09 |
| Qwen3.6 35B-A3B | `ggml-org/Qwen3.6-35B-A3B-GGUF` | apache-2.0 | 15/15 | 1.4s | 14/14 | 165.7 tok/s | 19.6GB | 互換性確認済み | 2026-10-09 |
| Qwen3.8 27B | `ggml-org/Qwen3.8-27B-GGUF` | apache-2.0 | 15/15 | 7.1s | 14/14 | 39.0 tok/s | 18.2GB | 互換性確認済み | 2026-10-09 |
| Gemma 4 26B-A4B | `ggml-org/gemma-4-26B-A4B-it-GGUF` | apache-2.0 | 14/15 | 1.5s | 14/14 | 176.7 tok/s | 14.7GB | 互換性確認済み | 2026-10-09 |
| Ministral 3 8B | `mistralai/Ministral-3-8B-Instruct-2512-GGUF` | apache-2.0 | 14/15 | 2.0s | 14/14 | 140.4 tok/s | 6.2GB | 互換性確認済み | 2026-10-09 |
| gpt-oss 20b | `ggml-org/gpt-oss-20b-GGUF` | apache-2.0 | 14/15 | 0.9s | 14/14 | 230.0 tok/s | 11.5GB | 互換性確認済み | 2026-10-09 |
| Gemma 4 E4B (QAT) | `google/gemma-4-E4B-it-qat-q4_0-gguf` | apache-2.0 | 15/15 | 1.8s | 13/14 (query_compile 4/5) | 181.1 tok/s | 3.4GB | 利用可能（一部失敗） | 2026-10-09 |
| Qwen3 8B | `Qwen/Qwen3-8B-GGUF` | apache-2.0 | 14/15 | 1.3s | 13/14 (query_compile 4/5) | 158.1 tok/s | 6.0GB | 利用可能（一部失敗） | 2026-10-09 |
| Qwen2.5 7B Instruct | `Qwen/Qwen2.5-7B-Instruct-GGUF` | apache-2.0 | 13/15 | 1.1s | 12/14 (query_compile 3/5) | 162.7 tok/s | 5.1GB | 利用可能（一部失敗） | 2026-10-09 |
| Qwen3.5 4B | `unsloth/Qwen3.5-4B-GGUF` | apache-2.0 | 11/15 | 1.4s | 12/14 (report 2/3, summary 0/1) | 209.0 tok/s | 3.4GB | 非推奨 | 2026-10-09 |
| Qwen3 4B | `Qwen/Qwen3-4B-GGUF` | apache-2.0 | 9/15 | 1.6s | 12/14 (query_compile 4/5, summary 0/1) | 240.3 tok/s | 4.0GB | 非推奨 | 2026-10-09 |
| Qwen2.5 1.5B Instruct | `Qwen/Qwen2.5-1.5B-Instruct-GGUF` | apache-2.0 | 7/15 | 0.9s | 8/14 (query_compile 1/5, server_chat 1/2, model_pick 1/2) | 445.4 tok/s | 1.6GB | 非推奨 | 2026-10-09 |

</details>

## 測定条件

- 費用は公開単価に応答のトークン数を掛けた推定値です。**2026-10-09 の単価**を使い、luna の 2 モデルだけは **2026-10-12 の単価**を使っています。
- ローカル測定環境は **RTX 4090**、**llama.cpp b11499**、**ctx 8192** です。GPU メモリーとトークン速度はこの環境での測定値で、最小ハードウェア要件ではありません。
- 解釈 1 件の費用は、15 件を連続実行したときの値です。OpenAI は繰り返しの指示入力にキャッシュ単価を適用する場合があります（応答の `cached_tokens`）。そのため、間隔を空けて単発で呼ぶと高くなる場合があります。`gpt-6-luna` のキャッシュなしの推定値は、**2026-10-12** の実測トークン数で 1 件当たり約 **$0.0008** です。

表のモデル ID、点数、時間、メモリー、費用の推定値、日付、記録されたエラー原文は維持しています。検査への合格は、ほかの入力でのタスク精度を保証しません。
