[English](count-people-in-a-photo.md) | [한국어](count-people-in-a-photo.ko.md) | [日本語](count-people-in-a-photo.ja.md)

# 写真の人数を数える

## 必要なもの

- 分析サーバーに接続したアプリ（ツールバーに **Analysis server connected** と表示されます）
- **Preparation** で準備した検出器
- この PC またはサーバーにある写真（JPEG または PNG）

## 手順

1. **New analysis** を開き、**Choose input** で写真を選びます。この PC のファイルは接続先のサーバーにアップロードされます。
2. **Write request** に知りたいことを書きます。例: `How many people are in this photo?`（日本語の依頼も解釈できます）。**Interpret request** を押します。
3. **Review request** で対象（person）と余分な条件がないことを確認し、**Review and create plan** を押します。
4. **Review plan** で準備状態と使う検出器を確認します。ここで検出スコアのしきい値を変えられます。**Start analysis with this plan** を押します。
5. 実行が終わったら結果の文を読みます。例: `Count of 'person': 6 (detection score at least 0.5, one photo). There is no accuracy evidence yet.` 根拠画像を開いて各ボックスを確認します。

## 知っておくこと

- 数は、表示されたしきい値で検出器が見つけた分です。小さい人、切れている人、隠れている人は見落とすことがあります。しきい値を下げると多く見つかりますが、誤ったボックスも増えます。
- 根拠画像の顔は、既定でぼかします。
- アプリが表せない部分が依頼にあると（例: 「ソファに座っている人」）、全員を黙って数えずに、何を判断できないかを伝えて聞き返します。

[使い方](README.ja.md) | [ドキュメント](../README.ja.md)
