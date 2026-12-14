[English](WINDOWS.md) | [한국어](WINDOWS.ko.md) | [日本語](WINDOWS.ja.md)

# Windows 10 / 11 の準備

**Windows 10/11はまだサポートしていません。** サーバーの移植とネイティブアプリ・インストーラーの試験が未完了です。この文書は開発目標と準備手順を説明し、検証だけを待つ利用可能なWindows版を意味しません。Linuxの試験成功やWindows wheelの存在だけでは、Windows対応を確認できません。

文書は英語・韓国語・日本語で提供します。アプリとインストーラーは **英語・韓国語を優先**します。日本語・簡体字中国語のアプリ画面は今後の範囲です。

## インストール範囲を選んでください

| 選択 | 現在のインストーラー範囲 | 残る確認 |
|---|---|---|
| アプリのみ | アプリ・Qt・ショートカット・アンインストール項目 | Windows でのビルド・導入・起動 |
| 別の機器で解析 | Ubuntu・組み込みサーバーへ接続するアプリ | Windows HTTP・SSH・キャプチャー試験 |
| この PC で解析 | Windows ローカルサーバーは準備中 | サーバー移植・導入契約・推論試験 |

未準備のサーバー・CUDA・モデルを導入済みと表示したり、Linux 用スクリプトを Windows で自動実行したりしないでください。削除時も AppData とリモートサーバーのモデル・タスクは保持します。WSL は別の今後の範囲です。

## ビルド条件を確認してください

| 構成 | 条件または制限 |
|---|---|
| プラットフォーム | Windows x64、CPython **3.12 x64** |
| アプリ依存関係 | ロックされたバージョン、PySide6 **6.9.2** と同じ Essentials・Addons・shiboken |
| インストーラー | Inno Setup **6.3 以上**、Git、機能を固定したクリーンなチェックアウト |
| ビルド場所 | **Python 本体を含め**ユーザーホームとリポジトリの外 |
| サーバーの固定版 | `onnx==1.22.0`、`onnxruntime==1.30.0`、`kiwipiepy==0.24.0` |

例の `C:\EfantasBuild` は新しい中立なビルド場所です。Python 本体がホーム内にある場合、venv だけを移動しても公開ビルド検査で拒否されます。Qt 6.9 の対象 OS は Windows 10 1809 以降と Windows 11 ですが、Efantas の実機合格範囲とは異なります。Windows バンドルは Windows で作成してください。Linux ファイルの拡張子変更では作成できません。インストーラーツールは PE ヘッダーで実際の x64 実行ファイルか確認します。

サーバー環境には ONNX の依存関係 `ml-dtypes==0.5.4` が導入されたとの報告があります。関連パッケージ・言語解析器の Windows wheel の確認報告は、導入・実行結果ではありません。準備ツールはロックファイルから対象バージョンを読みます。Kiwi の `cp39-abi3` wheel は Python 3.12 にも対応し、`kiwipiepy-model` データの導入は別扱いです。ONNX Runtime には Visual C++ ランタイムが必要です。事前検査は DLL の読み込みを確認し、ランタイムや GPU ドライバーを無断導入しません。DLL の再配布告知は別途確認してください。

[Qt 対応環境](https://doc.qt.io/archives/qt-6.9/supported-platforms.html) · [PyInstaller のビルド方式](https://pyinstaller.org/en/stable/operating-mode.html) · [ONNX Runtime 導入](https://onnxruntime.ai/docs/install/)

## 作成前に準備状態を確認してください

次のコマンドは任意の OS で計画のみを出力します。ホスト名・ユーザー名・API キー・サーバーアドレス・個人パスを報告に含めず、既存の報告を上書きしません。

```powershell
python deploy\desktop_preview\packaging\windows_readiness.py plan --mode remote --output windows-plan.json
```

固定パッケージのメタデータだけを照会します。ファイル名と SHA-256 を記録し、モデル・wheel のダウンロードや導入は行いません。

```powershell
python deploy\desktop_preview\packaging\windows_readiness.py plan --query-index --include-server --output windows-wheel-index.json
```

既存の OCR 照会は要件ファイル 2 個の固定 6 件・Python 条件と RapidOCR の `--no-deps` 方針を確認しました。全 18 件中 17 件には Windows CPython 3.12/x64 または universal wheel があり、`antlr4-python3-runtime==4.9.3` はソース配布でした。公式ソースの正確なファイルと SHA-256 のみ例外として認め、ファイル・版・ハッシュの変更は拒否します。このメタデータ照会の **ダウンロード・導入は 0 件**です。Windows でのソース導入・サーバー実行は未確認です。wheel 専用検査とソースビルドの必要性を別々に報告します。

[ANTLR 公式 setup](https://github.com/antlr/antlr4/blob/4.9.3/runtime/Python3/setup.py) · [配布メタデータ](https://pypi.org/pypi/antlr4-python3-runtime/4.9.3/json)

実際の Windows ビルド PC にアプリ依存関係を導入後、OS・Python・x64・正確な版・VC++ ランタイム・Qt 主要モジュールを確認してください。Qt 検査は別プロセスで最大 20 秒です。準備完了は **ビルド準備完了**を意味し、導入・GUI・カメラ・推論の合格ではありません。`--mode local` はサーバー移植未完了のため失敗します。Linux 回帰試験の ONNX Runtime 1.30.0 期待値・合成 wheel も Windows 実機の結果ではありません。

```powershell
& C:\EfantasBuild\venv\Scripts\python.exe deploy\desktop_preview\packaging\windows_readiness.py check --mode remote --output C:\EfantasBuild\windows-build-host.json
```

## Windows でアプリとインストーラーを作成してください

```powershell
py -3.12 -m venv C:\EfantasBuild\venv
& C:\EfantasBuild\venv\Scripts\python.exe -m pip install -r deploy\desktop_preview\packaging\requirements.txt
& C:\EfantasBuild\venv\Scripts\python.exe deploy\desktop_preview\packaging\windows_readiness.py check --mode remote --output C:\EfantasBuild\windows-host.json
& C:\EfantasBuild\venv\Scripts\python.exe deploy\desktop_preview\packaging\build.py --public --output C:\EfantasBuild\fix-windows-candidate
& C:\EfantasBuild\venv\Scripts\python.exe deploy\desktop_preview\packaging\windows_installer.py --public --bundle C:\EfantasBuild\fix-windows-candidate --output C:\EfantasBuild\fix-windows-candidate\installer --iscc 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
```

出力は `dist\EfantasDesktop\EfantasDesktop.exe`、版付きインストーラー EXE、SHA-256 ファイル、`windows-installer-readiness.json` です。インストーラーは `build-info.json` の版と同じソースコミットを要求し、アイコン・Apache-2.0 告知がなければ作成を停止します。`dist\EfantasDesktop` 全体を保持してください。アプリ導入自体には管理者権限を要求しません。実行中のアプリでは、先に検索停止・最小化・終了を選んでください。

導入案内は英語・韓国語を提供します。ツールは ISCC と両言語ファイルを確認し、不足時は公式インストールの修復を案内します。`Korean.isl` は Inno Setup 6.3.0 の公式訳で標準導入に含まれます。[韓国語ファイル](https://github.com/jrsoftware/issrc/blob/is-6_3_0/Files/Languages/Korean.isl) · [同梱規則](https://github.com/jrsoftware/issrc/blob/is-6_3_0/setup.iss)

**`--public` はビルド方式であり、公開承認ではありません。** 厳格なソース書き出し・指紋・凍結コードの個人パス検査を行います。候補は `native_install_tested=false`、`publication_ready=false` を記録します。対象 Windows の Qt・Chromium・FFmpeg・MSVC DLL 告知・ソース提供・独立した機密検査が終わるまでは内部候補として保管してください。Ubuntu の告知承認を Windows DLL に流用しないでください。GitHub アップロード・Release 公開・ワークフロー実行は自動で行わず、コード署名も未適用です。

## 導入言語と設定を保持します

初回導入時の英語・韓国語選択を `%LOCALAPPDATA%\Efantas\DesktopPreview\installer-language.json` に `version: 1`、`language: en` または `ko` で保存します。既存の有効な `desktop.json.language` が優先されます。再導入はマーカーを保持し、削除ツールも言語・アプリ設定を消しません。アプリ言語はアプリ設定で変更してください。

コマンドラインでは `/LANG=english` または `/LANG=korean` を指定できます。選択画面と初期言語の受け渡しはソースに実装済みですが、**Windows 実機の導入・初回起動は未確認**です。Linux の stub コンパイルは実際の Inno コンパイル・Windows 起動を代替しません。[言語オプション](https://jrsoftware.org/ishelp/topic_setupcmdline.htm) · [選択画面](https://jrsoftware.org/ishelp/topic_setup_showlanguagedialog.htm) · [前回の選択](https://jrsoftware.org/ishelp/topic_setup_usepreviouslanguage.htm)

## サーバー移植契約を完了してください

次は残るバックエンド契約であり、実装済みのアプリ機能ではありません。

1. `install_pc.sh`・`install_manager.py` に Windows の導入場所・準備理由・起動・照会・停止・再起動動作を提供してください。Linux bash・systemd をそのまま呼ばないでください。
2. `sllm_runtime.py`・`start_llm_server.sh` に解釈用と **別の画像用インスタンス**の Windows アダプターを提供してください。画像モデル・`--mmproj`、ポート分離、準備中の取消、アイドル・終了時の回収を含めてください。
3. サーバー起動前に `os.kill(pid, 0)` を Windows に適した生存・所有確認に置き換えてください。Windows では照会でなく対象終了になり得ます。他サーバーのランタイムを停止せず、プロセス群・ロック・子を整理してください。[Python 説明](https://docs.python.org/3.12/library/os.html#os.kill)
4. CPU/GPU の配置・変換・対応範囲、必要なドライバー・ランタイム・メモリ・非対応理由を capability として提供してください。pycuda ビルド依存関係と TensorRT/torch 経路もバックエンドで解決してください。
5. VC++ ランタイム確認、Kiwi wheel・データ導入、追加解析器の wheel・サイズ・導入失敗理由を提供してください。
6. Qt のカメラ・画面入力を現在の ingest 契約で受けてください。Windows アプリにサーバーの V4L2・X11 パスを要求しないでください。

## 実機でリリース条件を確認してください

対象機能と英語・韓国語 API 契約を先に固定してください。同じソースコミットから Ubuntu・Windows 候補を作成し、移植・修正を反映してください。リモート解析アプリ候補は並行試験できますが、アプリ＋サーバー Fix 全体にはローカルサーバーも必要です。

| 確認 | 合格条件 | 現在 |
|---|---|---|
| Windows 10/11 導入 | 新規・更新・削除・再導入、設定・アイコン保持 | 未実施 |
| アプリ操作 | 4 ユーザー画面、英語・韓国語、画像・動画・結果・根拠・停止・再接続 | 未実施 |
| 表示・入力 | 1280×720・1440×960、100/150/200%、カメラ・画面・ウィンドウ、権限拒否・切断 | 未実施 |
| 接続・パス | HTTP・SSH、空白・韓国語パス、GPU なしアプリ PC のリモート解析 | 未実施 |
| ローカルサーバー | 導入・自動起動・停止・再起動・GPU 準備・解析・復旧 | サーバー移植待ち |
| 公開 | 対象 Windows 告知・ソース提供、独立機密検査、ソース・成果物ハッシュ | 未完了 |

接続後は読み取り専用のバンドル検査も可能です。次のポートは既存サーバーへの接続 **例**です。

```powershell
& C:\EfantasBuild\fix-windows-candidate\dist\EfantasDesktop\EfantasDesktop.exe --api-url http://127.0.0.1:8790 --check-bundle C:\EfantasBuild\windows-read-check.json
```

実行ファイルのアイコンは PyInstaller `icon`、導入・削除のアイコンは [SetupIconFile](https://jrsoftware.org/ishelp/topic_setup_setupiconfile.htm) と [UninstallDisplayIcon](https://jrsoftware.org/ishelp/topic_setup_uninstalldisplayicon.htm) を使います。プロセス・ショートカットは AppUserModelID `com.efantas.desktop` を共有します。
