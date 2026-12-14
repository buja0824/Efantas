[English](read-text-and-plates.md) | [한국어](read-text-and-plates.ko.md) | [日本語](read-text-and-plates.ja.md)

# 文字とナンバープレートを読む

## 必要なもの

- [写真の人数を数える](count-people-in-a-photo.ja.md) の準備に加え、**Preparation** で準備した文字認識モデル（ない場合は計画が知らせます）
- 写真、またはリアルタイム入力の現在の場面。動画ファイルは読みません。

## 手順

1. **New analysis** を開き、写真を選びます。
2. 次のように書いて **Interpret request** を押します。
   - `Read the text on the sign.` — その物に書かれた文字を読みます。
   - `Read the license plate of the black car.` — 車を見つけてから、そのナンバープレートを読みます。
   - `Find the car whose plate contains 7.` — プレートの文字に 7 を含む車を返します。
3. 解釈（プレートや文字は、それが書かれた物に属する役割です）と計画を確認し、**Start analysis with this plan** を押します。
4. 物ごとに読んだ文字とそのボックスを見ます。読めなかった文字は **Text could not be read** と理由で示します。例: "The text could not be read with sufficient confidence."

## 知っておくこと

- 「書かれた場所」は 1 段階だけ使います。文字と、その文字が書かれた物です。「クレーンに付いた標識」は標識を読み、クレーンの部分は表せなかった部分として知らせます。
- アプリは文字を読むだけです。意味の説明や計算（例: 価格の合計）はしません。

[使い方](README.ja.md) | [ドキュメント](../README.ja.md)
