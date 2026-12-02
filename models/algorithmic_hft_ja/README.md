# 『Algorithmic and High-Frequency Trading』日本語版PDFの可逆圧縮

日本語325ページと英語原著321ページを収録したPDFを、元のベクトル輪郭、画像、検索用テキスト、対訳リンク、しおりを維持して小さくする。対象は2026年12月3日に作成した日本語版。本文・図版・PDFそのものは利用者が用意する。

## 実行

WSL UbuntuのPython 3.12、pikepdf 8.7.1、Pillow 10.2.0、libdeflate 1.19、libjpeg-turboの `jpegtran` 2.1.5、qpdf 11.9.0で検証した。Ubuntuのパッケージ名は `python3-pikepdf`、`python3-pil`、`libdeflate0`、`libjpeg-turbo-progs`、`qpdf`。ライブラリを導入したPythonインタープリターで、リポジトリのルートから実行する。

```bash
python3 models/algorithmic_hft_ja/optimize.py bilingual.pdf bilingual-optimized.pdf
```

`--jpegtran /path/to/jpegtran` で実行ファイルを指定できる。`--jobs` の既定値は6。出力には新しいファイル名を指定する。作業中のPDFは出力先と同じディレクトリに一時保存し、終了時に削除する。出力の確定にはハードリンクに対応したローカルファイルシステムを使用する。

## 処理と照合

1. 原著ページに埋め込まれたベクトルを調べ、5回以上現れる同一の塗りつぶし輪郭をPDFのForm XObjectとして共有する。各ページの描画命令は、座標を丸めずに、使用頻度の高い輪郭から短いローカル名で参照する。
2. 埋め込みJPEGのハフマン符号を再構成する。量子化表、サンプリング、復号後の全画素、および同じ条件で再変換したJPEGが一致する場合のみ、元より短い表現を採用する。Flateストリームはlibdeflateのレベル12で圧縮し、小さくなったものを採用する。
3. ページ資源の辞書とストリームを内容で照合して重複をまとめる。出力のページ数を確認し、`qpdf --check` に合格したファイルを保存する。

上記環境で元の全646ページから再実行し、配布版とバイト数・SHA-256が一致した。環境が変われば、ライブラリやPDFのオブジェクト番号・文書IDによってファイルサイズやハッシュも変わり得る。

| ファイル | バイト数 | SHA-256 |
|---|---:|---|
| 元の日本語版 | 98,240,785 | `d030f9dd51662eecdac083095c092bde67e18afb00f5f8c196754f5589bddc7d` |
| 配布用圧縮版 | 43,807,191 | `41388aa2cec0d4dc6917be40eb3e122d0c575f9fe4c58e7e3403eca9789492ef` |

再生成したPDFの誌面・テキスト・リンクを照合するにはPyMuPDFを使用する。第2エンジンでのサンプル比較にはPopplerの `pdftoppm`（`poppler-utils`）を使用する。

```bash
python3 models/algorithmic_hft_ja/verify_pdf.py bilingual.pdf bilingual-optimized.pdf --poppler required
```

配布版の照合値と保存先は [artifacts.json](artifacts.json) に記録している。
