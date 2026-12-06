# 归一表

`charmap.json`：单字到单字的映射（5,255 条），把繁体、异体统一到一个检索字形。`plain` 模式下查询和正文都先过这张表。

- 来源：`open-guji/kaiyuanguji-web` 的 `fulltext/charmap.json`（2026-12-06 原样复制）。
- 版本标识：文件内容的 SHA-256 前 8 位，响应里回显为 `charmap@<前8位>`。
- 三方对照清单（Unihan、OpenCC、全库字频）在 `review/`，待人审后出新版；「著/着」这类是否归一属产品决定，先不动。
