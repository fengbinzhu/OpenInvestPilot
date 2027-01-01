# 本地字体

来源为 npm 的 `@fontsource-variable` 系列。每款均按 SIL OFL 1.1 分发，许可与版权声明见同目录的 `OFL-*.txt`。文件名末尾为 WOFF2 内容的 SHA-256 前 12 位。

| npm 包 | 版本 | 网站字体 | 处理 |
| --- | --- | --- | --- |
| `geist` | 6.0.1 | OIP Sans | Latin 和 Geist Extra 的界面箭头，wght 400–600 |
| `newsreader` | 6.0.2 | OIP Serif | Latin，opsz 72、wght 450 静态化 |
| `noto-sans-sc` | 6.0.1 | OIP Han Sans | 横排字形，wght 400–600。界面字单独打包，完整字库按需分片 |
| `noto-serif-sc` | 6.0.1 | OIP Han Serif | 横排界面字与分片的证券名称，wght 600 静态化 |

中文界面使用带 CN 后缀的拉丁字体别名，引号、省略号和破折号交给中文字体。两个别名共用各自的拉丁字体文件。界面字取自 `index.html` 和 `web/*.js`，并包含这组中英文共用的标点。

## 重新生成

在仓库外的空目录下载来源包，使用独立 Python 环境安装构建工具。以下命令从仓库根目录运行，将 `PACKS` 换成该目录的路径。

```sh
npm pack --ignore-scripts --pack-destination PACKS @fontsource-variable/geist@6.0.1 @fontsource-variable/newsreader@6.0.2 @fontsource-variable/noto-sans-sc@6.0.1 @fontsource-variable/noto-serif-sc@6.0.1
python -m pip install fonttools==4.69.1 brotli==1.2.1
python scripts/build_fonts.py PACKS
```

脚本会核对来源包摘要，更新字体、许可、`fonts.css` 和首页预加载路径。部署与日常测试无需安装字体工具。

### 行情标题

证券名称需要的额外汉字按出现频率分片，每片最多 128 个字。浏览器按需加载，首页共用的界面字体保持独立。`scripts/market-title-characters.txt` 只保存去重字表，普通构建无需行情目录。新增证券的生僻字暂时由站内正文与系统字体补齐。

维护字表时，给上述构建命令加上 `--market-data-dir /pan1`，脚本只会从两个市场的 `data/raw` 中读取 `stock_basic.csv` 和 `etf_basic.csv` 的名称列。请同时提交更新的字表、样式表与字体分片。
