# WSL から Gemini を呼ぶ

確認日 2026-12-02 JST

Gemini を呼び出すときは、Ubuntu WSL の Google Antigravity CLI `agy` を使う。Windows からは `wsl.exe -d Ubuntu -- bash -lc 'agy --version'` で起動経路を確かめられる。

## CLI で実行する

`agy models` で利用できる Gemini モデルを確認し、非対話実行は `agy -p` で行う。Google 認証が必要な場合は、WSL の端末で対話版の `agy` を起動してログインする。 [Antigravity CLI の非対話実行](https://antigravity.google/docs/cli/headless/)

```bash
agy -p 'OKとだけ返して' --model gemini-4-hydrogen-low --output-format json --print-timeout 25s
```

`agy` 1.5.22 と Gemini 4 Hydrogen（Low）で、この入力に対する応答 `OK` と正常終了を確認した。

## Bash のエイリアス

Ubuntu WSL の `~/.bash_aliases` で、対話 Bash の `gemini` を `agy` に割り当てる。

```bash
alias gemini='agy'
```

エージェントのコマンド実行やスクリプトからは `agy` を直接呼び出す。
