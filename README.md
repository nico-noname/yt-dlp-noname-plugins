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

