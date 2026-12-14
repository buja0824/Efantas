[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md)

# テスト・参照アセット

モデル変換、エンジン検査、共通タスクのテストに使うファイルです。再配布する場合は、出典情報も維持してください。

| ファイル | 用途 | 出典 |
|---|---|---|
| `ref_street.jpg` | 変換の同等性確認（`export_detector.py`、`export_clip.py`）、`verify_engine --smoke` の実行用コピー、人数 API テスト用の実写画像 | Wikimedia Commons。詳細は以下をご確認ください |
| `stanford_cars_classes.json` | 車種属性の判定に使うクラス名の一覧。データセットの画像は含みません | Stanford Cars データセットのクラス名 |

## `ref_street.jpg` の出典

| 項目 | 記録 |
|---|---|
| 原題 | Traffic and pedestrians on Calle Velásquez near Catedral San Nicolás de Bari in Porlamar, Venezuela |
| 作者 | Wikimedia Commons の貢献者 Wilfredor による本人撮影 |
| ライセンス | **CC0 1.0 Universal Public Domain Dedication**。この宣言では帰属表示は必須ではありませんが、出典を保持しています |
| 取得日 | 2026-10-08 |
| 原寸 | 2367×1374 |
| 原本 SHA-1 | `2777f46f3ec67af9d3e71fadebb5e5b541e75564`。Commons の記録と照合しました |
| 変更内容 | 1280×743 に縮小しました。JPEG 品質は 88 です |
| 現ファイルの SHA-256 | `ca5c59e58ab29b8b93d2206dd3d8d42c18abf26b468c446443278670f2ab1dd9` |

[原本とライセンス記録](https://commons.wikimedia.org/wiki/File:Traffic_and_pedestrians_on_Calle_Vel%C3%A1squez_near_Catedral_San_Nicol%C3%A1s_de_Bari_in_Porlamar,_Venezuela.jpg)

**内容確認、2026-10-08：** 現 PC の RT-DETR r18vd 検出器でスコア ≥ 0.5 としたところ、人 11 名、乗用車 3 台、オートバイ 1 台を検出しました。11 個の人物ボックスがすべて実際の人物であることを目視で確認しました。ナンバープレート `001-098` が見えます。この記録は当該アセットの観察結果で、精度ベンチマークではありません。
