# Mac のディスク容量の整理（年末）

確認日: 2026-12-19（日本時間）。容量は GiB（2^30 bytes）。
MacBook Pro（M5・32 GB・内蔵 460 GiB）、macOS 27.2.1。
`df` / `du`、各ツールの CLI、Git の状態から確認した。

## 状態

| 時点 | 空き | 使用率 |
|---|---:|---:|
| 開始時 | 66.2 GiB | 85% |
| キャッシュ類の整理後 | 87.4 GiB | 80% |
| モデル・シミュレータ・venv の整理後 | 188.3 GiB | 57% |

ここまでで約 122 GiB、下記の Git の整理でさらに約 1.8 GiB を解放した。
その後 macOS 27.3 の更新準備が始まり、空きは一時的に 162.5 GiB になった（更新用ボリュームが 16 GiB）。インストール後に測り直す。
SMART は Verified、スワップ 0、バッテリーは 45 サイクル・最大容量 100%。

## 実施したこと

解放量は各手順の前後の `df` の差。他のプロセスも動いているため概算として扱う。

| 対象 | 実施したこと | 解放量 | 検証 |
|---|---|---:|---|
| Ollama のモデル 8 本 | `ollama rm` で全削除 | 83.72 | `ollama ps` でロード中なしを確認。削除後は 0 本・blob 残存 0。アプリと設定は保持 |
| iOS シミュレータ 6 台 | アプリデータを退避してから `xcrun simctl delete` | 約 16.2 | 全台 Shutdown。中身は自作アプリと数 MB のデータのみ |
| Xcode の iOS DeviceSupport・DerivedData | 削除 | 7.00 | Xcode とビルドが動いていないことを確認 |
| HuggingFace の xet キャッシュ | 削除 | 5.48 | hub 側からのリンクなし。モデル 8 件は残存 |
| npm キャッシュ | `npm cache clean --force` | 3.94 | `_npx` は残る |
| Downloads のインストーラ | dmg 8 本・zip 3 本を削除 | 2.06 | dmg は未マウント。zip は展開済みフォルダとファイル数・バイト数が一致したものだけ |
| pip キャッシュ | `pip cache purge` | 1.20 | — |
| 起動できない venv 6 個 | 削除（未再作成） | 1.07 | Git の無視対象で追跡ファイル 0。原因は下記 |
| Homebrew | `brew cleanup` | 0.57 | — |
| pnpm | `pnpm store prune` とメタデータキャッシュの削除 | 0.53 | CLI 報告は 1.1 GB |
| uv キャッシュ | `uv cache prune` | 0.38 | CLI 報告は 3.4 GiB。使用中の 5.5 GiB は残る |

整理後に `uv` / `pnpm` / `npm` の起動、ワークスペース `.venv` の import、Git の作業ツリーが変更なしであることを確認した。

- シミュレータの解放は削除直後の `df` に 1.4 GiB しか現れず、約 20 秒後に 16 GiB が反映された。APFS は回収が遅れる。
- uv と pnpm は CLI の報告より実際の解放が小さい。venv や `node_modules` と実体を共有しているためと推定する。
- `uv cache prune` は未使用のエントリだけを消す。全削除は `uv cache clean`。

## 退避・保護したもの

- シミュレータ 6 台の Apple 以外のアプリコンテナを `_data/simulator-app-data-20261219/` に保存した（1.4 MiB、Git 管理外）。
  `manifest.tsv` に名前・`deviceType`・`runtime` があり、`xcrun simctl create "<名前>" <deviceType> <runtime>` で同名のデバイスを作り直せる。
  `WSET/AppStoreAssets/Screenshots/iphone-6.5/manifest.json` が撮影に使ったデバイス名を記録している。
- Downloads にあった Apple の秘密鍵（`.p8`）は削除せず、権限 600 の専用フォルダへ移した。ハッシュとダウンロード元属性は移動前後で一致。
- 標準シミュレータ 4 台（データあり、13 GiB）と iOS ランタイム 2 つ（15.4 GiB）は残した。
- 写真ライブラリ（22 GiB）、クラウド同期フォルダ、Downloads の個人書類には触れていない。ゴミ箱は権限不足で未確認。
- 個人データの中身・鍵の ID と保存先はこの公開リポジトリに保存しない。

## Git リポジトリの同期と整理

origin の main・全ブランチ・タグ 6 本が 2026-12-13 に書き換えられていた（個人情報と作業マシンのパスの除去）。
この Mac のクローンは書き換え前のままで、`git fetch` 後に `ahead 2265, behind 2266` と表示された。`git pull` では追従できない。

| 手順 | 内容 | 検証 |
|---|---|---|
| 追従前の確認 | ローカルに固有の作業がないことを確かめる | ブランチ 4 本が書き換え前の origin と同一コミット。新旧のコミット一覧（日時と件名）の差は、ハッシュを含むマージ件名 2 件だけ |
| main の追従 | `git reset --keep origin/main` | 未コミットの変更を保持したまま origin/main と一致 |
| 旧ブランチ・タグ・stash | ローカルブランチ 3 本を削除、`git fetch origin --tags --force`、stash 1 件を破棄 | stash の 2 行は origin/main に取り込み済み |
| 旧履歴の削除 | `ORIG_HEAD` を消し、`git reflog expire --expire=now --expire-unreachable=now --all` と `git gc --prune=now` | オブジェクト 76,819 → 60,840。旧コミットは参照不能、全 ref に旧アドレスなし、`git fsck` は問題なし |
| リモートブランチ 3 本 | `git push origin --delete` | PR #14〜#16 でマージ済み。先端の 1 コミットは main と同じ置換を古い版に当てたもので、固有の内容なし |
| `node_modules` 6 個と `EitanQuest/build` | 削除（約 1.8 GiB） | Git の無視対象で追跡ファイル 0。開発サーバーは動いていない |

- 履歴を書き換えたら、ほかの端末のクローンは `reset` で追従する。旧履歴の ref やタグを push すると、除いた内容が戻る。
- `reset` の直後は `ORIG_HEAD` が旧コミットを指すので、`git gc` の前に消した。
- origin の未マージブランチ 7 本と `gh-pages` は作業中のものとして残した。
- 削除した `node_modules` は komorebi-3d・gto・pokemon・shurijo-3d・shionagi-2am・monster_gate。使うときに各プロジェクトで入れ直す。

## venv が import できなくなる原因

この Mac は PATH の先頭が miniforge base の Python で、uv で作った venv の `bin/python` がそこへのリンクになることがある。
2026-09-13 に miniforge base が Python 3.12 から 3.14 に変わり、3.12 で作った venv が
`lib/python3.12/site-packages` を読めず `ModuleNotFoundError` になっていた。
サイズもリンクも正常に見えるので、キャッシュ整理の副作用と誤認しやすい。

- 見分け方: `.venv/pyvenv.cfg` の `home` と `version_info` を `.venv/bin/python --version` と比べる。
- 作り直すときは uv 管理の Python を指定する（例: `uv venv --python-preference only-managed`）。
- 削除した 6 個: `WSET/wset_l3_question_corpus/.venv`、`quant-agent-benchmark` 配下の 4 個、別リポジトリの 1 個。
  使うときに各ディレクトリで `uv sync` する。

## 残り（未実施）

- macOS 27.3 は更新準備中で、インストールと再起動が残る。Command Line Tools 27.3 と Homebrew の 31 件も更新待ち。
- 中身を見て決める候補（急がない）:

| 候補 | 容量 | メモ |
|---|---:|---|
| OCR 作業のキャッシュ | 10 | 進行中の作業に属するため保持 |
| Codex の作業コピー | 7.9 | 未 push の変更の有無を未確認 |
| HuggingFace のモデル | 7.1 | 翻訳・音声認識 |
| Claude デスクトップの VM | 6.8 | 使えば再取得される |
| 画面収録 1 本 | 5.6 | 8 か月前 |
| uv キャッシュの残り | 5.5 | `uv cache clean` で全削除できる |
| Claude Code のセッションアーカイブ | 2.6 | — |
| 使っていない可能性のあるアプリ | 約 11 | iMovie・GarageBand・Cursor・Blender・Steam など。最終使用日は取得できず |

- 常駐: Citrix・Adobe・Zoom・Google の起動項目が多い。Citrix は使用中。
