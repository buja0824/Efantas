[English](find-people-by-clothing.md) | [한국어](find-people-by-clothing.ko.md) | [日本語](find-people-by-clothing.ja.md)

# 服装で人を探す

## 必要なもの

- [写真の人数を数える](count-people-in-a-photo.ja.md) の準備に加え、**Preparation** で準備した属性判定器

## 手順

1. **New analysis** を開き、写真を選びます。
2. 服装を含めて依頼を書きます。例: `Find people wearing a red cap and a black leather jacket`。**Interpret request** を押します。
3. **Review request** で条件を確認します。`headwear color: red`、`outerwear color: black`、`outerwear material: leather` のように一つずつ条件になり、すべてを満たす必要があります。**Review and create plan**、**Start analysis with this plan** の順に押します。
4. 人ごとに **Matches**、**Does not match**、**Unknown** を見ます。Unknown には理由が付きます。例: "The target is occluded."

## 語彙にない言葉

基本の語彙は、人の上着・下衣・髪・帽子・アウターとその素材・眼鏡・かばん・性別表現、車両の色・車種・タクシーかどうか・緊急車両です。対象を表すほかの言葉（`striped`、`lying down`、`dented`）も条件として残りますが、アプリは自分では判定せず、**確認が必要な候補** として絞り込みます。**Review candidates** で文が正しいかを自分で確認するか、ローカルモデルや外部モデルに確認を任せます。確認前の候補は数に入れません。

人についてのこうした自由な語句は、既定でオフです。設定でオンにするには、先に同意を求めます。

## 知っておくこと

- 条件ごとに判定スコアとしきい値が表示されます。モデルの出力値であり、この写真で測った正確さではありません。
- 「Unknown」は「Does not match」ではありません。数には入れません。

[使い方](README.ja.md) | [ドキュメント](../README.ja.md)
