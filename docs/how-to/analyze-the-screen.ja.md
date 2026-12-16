[English](analyze-the-screen.md) | [한국어](analyze-the-screen.ko.md) | [日本語](analyze-the-screen.ja.md)

# 画面に映っているものを分析する

## 必要なもの

- このPCのカメラまたは画面。詳細設定では、代わりに分析サーバー自身の画面やカメラを使えます。
- 場面を分析サーバーへ送ることへの同意。送る前にアプリが確認します。

## 手順

1. **New analysis** を開きます。**Input method** で **Live screen or camera** を選びます。**This PC’s camera and screen** でカメラ、画面、またはウィンドウ 1 つを選び、プレビューを確認し、必要なら範囲を選び（**Select on the preview** または **Select in the larger view**）、送信に同意して **Send the selected scene** を押します。分析サーバー自身の画面やカメラを使うには、**Use another device’s camera or screen (advanced)** を開いて **Check available screens and cameras** を押し、**Server PC screen** または **Server PC camera** を選び、キャプチャに同意して **Start capture session** を押します。
2. キャプチャが始まったら **Prepare live video analysis** を押してライブ入力を選びます。入力を選ぶまでは要求を解釈できません。
3. 現在の場面について聞き、**Interpret request** を押します。例: `How many people are visible now?` 「今」を聞く質問は、分析を開始した瞬間にキャプチャした 1 枚を 1 回分析して答え、結果は自動では更新されません。新しい場面で調べるには **Analyze the current scene again** を押します。
4. しばらく見続けるには、時間にわたる数を聞きます。例: `How many people pass by while you watch?` 計画に見続ける時間（既定 20 秒）が表示され、終わると 1 回答えます。
5. 解釈と計画を確認し、**Start analysis with this plan** を押します。使い終わったら **Stop capture** を押します。キャプチャの停止と分析の取り消しは別のボタンです。

## 知っておくこと

- 受け取った場面はセッションの短いバッファーにだけサーバーに残ります。場面や最近の区間を入力として使うとき、または分析の根拠として残るときだけファイルとして保存します。成功した分析は、根拠として示す場面（「今」を聞く質問なら分析した場面そのもの）を結果とともに残します。
- このPCのカメラや画面を送っている間は、プレビュー上の小さな枠（とキャプチャのバナーの1行）に、入力の状態、1秒あたりの場面数、フレーム番号、最後の場面の時刻、分析の状態（待機・実行中・最後の時刻）が表示されます。表示する項目はアプリ設定の **Live input display** で選べます。
- 終わりなく見続けたり通知を送ったりはできません。決めた時間だけ見続けてから 1 回答えます。
- サーバー自身の画面のキャプチャ（詳細設定）には、サーバーの X11 デスクトップセッションが必要です。モニターがない、サーバーがデスクトップのログインセッション内で動いていない、または Wayland セッションの場合は、キャプチャできるサーバーの画面がないとアプリが表示します。

[使い方](README.ja.md) | [ドキュメント](../README.ja.md)
