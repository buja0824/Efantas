[English](mcp.md) | [한국어](mcp.ko.md) | [日本語](mcp.ja.md)

# 外部LLMをMCPで接続する

Efantasはstdio方式のMCPサーバーを提供します。デスクトップアプリと同じ分析サービス・実行記録を利用します。

## クライアント設定

サーバー依存パッケージを導入したPython環境を使用してください。例示パスは、MCPプロセスを起動するPC上の絶対パスに置き換えてください。

```json
{
  "mcpServers": {
    "efantas": {
      "command": "/path/to/server-venv/bin/python",
      "args": ["/path/to/efantas/deploy/pc_tools/mcp_server.py"],
      "env": {
        "EFANTAS_OPS_URL": "http://127.0.0.1:8790",
        "EFANTAS_MCP_WRITE": "off"
      }
    }
  }
}
```

## 権限を確認して選択する

| ポリシー | 意味 |
|---|---|
| `off` | 読み取り専用の開始設定です。分析・書き込みツールを拒否します。 |
| `confirm` | 既定値です。既存の機器変更は確認チケットを使いますが、共通分析ツールはそのチケットなしで実行できます。 |
| `on` | 書き込みを有効にする前に各ツールの実際の作用を確認してください。 |

MCPクライアント側のユーザー確認も適切に設定してください。MCPポリシーはHTTPサーバー全体の認証を置き換えません。信頼できる接続で利用してください。

## タスクの流れ

`task_capabilities` → `register_image` / `register_video` → `interpret_request` / `submit_task` → `make_plan` → ユーザー確認 → `start_run` → `get_run` / `get_run_evidence`です。

登録するファイルは、LLMクライアントPCだけでなく、**分析サーバーから読めるパス**で指定してください。デスクトップでは入力をアップロードできます。動画のアップロードは512 MiBまでで、それ以上はサーバー上のパスで登録します。

準備不足や必須条件の未対応理由は保持してください。不明・部分的な根拠を確定回答に変換しないでください。停止は`cancel_run`で要求し、要求中の`cancelling`と確認済みの`cancelled`を区別してください。


[文書一覧](README.ja.md) | [プロジェクト紹介](../README.ja.md)
