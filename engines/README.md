# engines：具体算法的实现

一个引擎一个子目录，各自有依赖、构建、服务、部署和单测，**对外只暴露 `api/` 定的 HTTP 接口**。

- [`manticore/`](manticore/)：Manticore Search（倒排、单字＋双字 token）＋ SQLite 原文库。当前采用。

加新引擎：新建子目录，实现 `api/` 的接口，用 `benchmark/` 跑出报告，达到的一致性等级写进它的 README。
