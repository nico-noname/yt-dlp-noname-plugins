# yt-dlp-plugins
yt-dlp プラグイン置き場です。

## 使い方

pip でインストールできます。yt-dlp と同じ Python 環境に入れてください。

```bash
pip install git+https://github.com/nico-noname/yt-dlp-noname-plugins.git
```

pipx で yt-dlp を入れている場合は `pipx inject yt-dlp git+https://github.com/nico-noname/yt-dlp-noname-plugins.git`、uv tool の場合は `uv tool install --with git+https://github.com/nico-noname/yt-dlp-noname-plugins.git yt-dlp` です。

または、このリポジトリを yt-dlp のプラグインフォルダに配置するか、`--plugin-dirs` で指定します。exe 版など pip が使えない場合はこちらです。
- [yt-dlp's documentation](<https://github.com/yt-dlp/yt-dlp#installing-plugins>)

## X Spaces の最初から録音

配信中の X Spaces（音声スペースのみ）に `--live-from-start` を付けると、途中から参加しても最初から録音できます。スペースの URL でも、スペースが埋め込まれたツイートの URL でも効きます。

```bash
yt-dlp --live-from-start -N 8 <スペースまたはツイートのURL>
```

- `-N 8`（並列ダウンロード）がおすすめです。単一接続だとほぼ実時間ペースでしか追いつけません。
- ホストがミュートしていた区間は音声データ自体が無いため、その分詰まって録音が短くなります。
