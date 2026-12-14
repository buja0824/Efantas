[English](interpretation.md) | [한국어](interpretation.ko.md) | [日本語](interpretation.ja.md)

# 解釈と確認質問の補助契約

**開始手順:** 保存済みの質問・選択肢 ID を送る前に、確認質問の capability を確認してください。これらのフィールドは `/api/v1` 応答データと解釈要求の本文に属します。厳密な v0 TaskSpec、PlanSpec、RunRecord、Data の Schema を拡張せず、保存文書のハッシュを変更してはいけません。共通の不変条件は[契約の概要](README.ja.md)を参照してください。

## Capability と互換性

`GET /api/v1/capabilities` は `data.interpretation.clarification` を提供します。

```json
{
  "version": 1,
  "choices": true,
  "request_fields": ["clarification_id", "option_id", "reply"],
  "ttl_s": 86400,
  "reply_max_chars": 500,
  "follow_up_marker": "추가 설명",
  "origin_values": ["server", "model"],
  "reason_values": {
    "server": ["unused_role", "interpretation_incomplete"],
    "model": ["ambiguous_request", "inexpressible_request"]
  },
  "errors": [
    "clarification_id_required", "clarification_id_invalid", "option_id_invalid",
    "clarification_answer_required", "clarification_not_found", "clarification_expired",
    "clarification_mismatch", "clarification_option_not_found", "reply_too_long"
  ]
}
```

整数の `version: 1` と boolean の `choices: true` の場合だけ ID 回答を許可します。応答にも有効な質問 ID と選択肢が必要です。宣言がない、不正、未対応、または応答に保存 ID がない場合は、従来の `options: string[]` と自由文の `reply` を使用してください。capability や提案された選択肢は実行同意を与えず、次の要求を開始しません。

## 確認質問の応答

解釈要求 `POST /api/v1/tasks` の HTTP 200 応答には次が含まれる場合があります。

```json
{
  "clarification": {
    "question": "Continue without this condition, or rewrite the request?",
    "options": ["조건 없이 진행"],
    "origin": "server",
    "reason": "interpretation_incomplete",
    "clarification_id": "clar_0123456789abcdef01234567",
    "choices": [{"option_id": "opt_0123456789ab", "label": "Continue without the condition"}]
  }
}
```

これは説明用の断片であり、完全な応答例や単独で有効なコマンドではありません。ID は `clar_` の後に小文字16進数24文字、`opt_` の後に小文字16進数12文字です。末尾改行は許可しません。サーバーが質問を保存できない場合は、capability 宣言があっても `clarification_id` と `choices` の両方を省略します。

サーバー作成の `question` と `choices[].label` は要求言語に従います。モデル作成の文は生成時の言語を保持します。旧クライアントが選択肢を `reply` として送れるよう、legacy `options` は韓国語のサーバー選択肢を含む元の意味と文を保持します。空や重複した選択肢は `choices` から除外するため、両配列を位置で結び付けないでください。`option_id` で識別し、表示名はエスケープしてください。

`origin` と `reason` はサーバーの範囲質問とモデルの質問を区別します。既存の `readiness.reasons[].code` は互換性を維持するため、サーバーの `unused_role` に `inexpressible_request` が付く場合もあります。文章やこの readiness コードから出典を推測しないでください。出典の欠落・未知値は一般案内として扱います。

## 回答要求と文脈

**元の** `text`、`input_id`、`selection`、`example`、`identity` の文脈を再送してください。現在の `clarification_id`、選択した `option_id`、任意のユーザー追加文 `reply` を加えます。翻訳された表示名を選択肢の意味として送らないでください。選択肢 ID がなければ、`clarification_id` と空でない `reply` が自由回答です。

サーバーは、前後空白を除いた原文、入力 ID、selection、example、identity に質問を結び付けます。identity の空文字と省略は同じです。選択した `llm` プロファイルは文脈に含まれず、変更できます。2回目の質問も元の要求と2回目の ID を使用し、前の回答は自動累積しません。

サーバーは保存済みの元の選択肢の意味を解釈入力に付加し、その後にユーザーの追加文を付けます。元の選択肢や翻訳名を `reply` に繰り返しても同じ回答を二重に追加しません。追加文と結合した意味にはサーバーの500文字規則を適用します。追加文のない長い選択肢には従来の切詰め規則を維持します。アプリは表示名から意味を再構築しません。

ID は翻訳文や表示順ではなく、元の質問・選択肢の意味と文脈を使用します。同じ保存済みサーバー質問は言語をまたいで ID を保持できます。同じ要求への新しいモデル応答は、別の質問・ID または完成したタスクを生成できます。別 ID は新しい質問です。同じ有効 ID で入力、要求、参照、選択の文脈が変わらない場合だけ、選択と追加文を保持してください。表示だけの更新は新しい同意を与えません。明示的な新規要求の送信は従来の手順で以前の実行承認を解除します。

## 解釈成功

回答を付加した場合、HTTP 201 は `interpretation.reply: {text, clarification_id?, option_id?, label?}` を含みます。`text` は空白・長さ処理後に実際に付加した回答、`label` は現在言語の選択肢名です。legacy 回答にも `{text}` を返します。この記録は変更していない `task.request` と別に表示してください。保存要求の `추가 설명` マーカーを解析・翻訳しないでください。

## 解釈前のエラー

| HTTP | コード | クライアントの動作 |
|---|---|---|
| 400 | `clarification_id_required` | 質問 ID なしの選択肢 ID はクライアントの不具合です。自動再試行しないでください。 |
| 400 | `clarification_id_invalid`, `option_id_invalid` | 不正 ID を拒否し、表示名から修復しないでください。 |
| 400 | `clarification_answer_required` | 選択肢の選択または回答入力を案内します。 |
| 404 | `clarification_not_found` | 古い回答の結合を捨て、ID なしで元の要求を明示的に再解釈する手順を提示します。 |
| 409 | `clarification_expired`, `clarification_mismatch` | 同じ明示的な原文再解釈を提示し、自動再送しないでください。 |
| 400 | `clarification_option_not_found` | 応答の選択肢を再表示します。 |
| 400 | `reply_too_long` | 追加文を短くするよう案内します。 |

サーバーは質問 ID より先に入力を検査します。入力欠落は HTTP 404 `input_not_found` です。期限切れ記録が検索前に削除されると `clarification_not_found` になる場合があります。欠落と期限切れには同じ明示的復旧を提示します。TTL の適用はサーバーが担当し、クライアント時刻で推測しないでください。ローカルで無効・古い文脈から ID 要求を送信しないでください。

## 解釈診断と言語

サーバーの警告、repairs、準備文、サーバー作成の未表現部分は要求言語に従います。ユーザー・モデルの原文、Schema 診断、ノード・ポート・型名、保存済みの意味フィールドをアプリで書き換えないでください。`details.errors[]` は最初に `kind` を確認します。値は `json`、`shape`、`schema`、`semantic` で、semantic だけが `code` を持ちます。Schema 項目には `path` と検証器の英語原文が残る場合があります。`details.issues[]` は `code` を使用し、グラフ全体の問題には `path` がない場合があります。`bad_params` やポート診断も原文のままの場合があります。文章の言語からエラーを分類しないでください。

生成言語方針、元のハッシュ、残る翻訳範囲は[アプリの言語](app-language.ja.md)に定義します。確認質問は分析実行ではありません。これらのフィールドによってモデル準備、計画確認、外部送信同意、コマンド受付確認が免除されることはありません。
