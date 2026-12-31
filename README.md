# Apotris 简体中文版（Switch 编译工程）

基于开源自制游戏 [Apotris](https://gitea.com/akouzoukos/apotris)（AGPL-3.0）的简体中文汉化补丁，
由 GitHub Actions 在云端编译出 `Apotris.nro`。

- 翻译表：286 条 UI 文案英→中
- 字库：`GameHanFont-16px.ttf` 生成的 16×16 点阵，476 汉字，与翻译用字 100% 匹配
- 渲染：UTF-8 解码 + 中文逐像素绘制，运行时翻译钩子，不改动原版 UI 源文件

## 一键编译
进入本仓库的 **Actions** → 左侧 **Build Apotris CN (Switch)** → **Run workflow**。
约 5–15 分钟后，在本次运行的 **Artifacts** 下载 `Apotris-CN-Switch`，
解压得到 `Apotris-CN.nro`，放到 Switch SD 卡 `/switch/` 目录即可启动（需 Atmosphere）。

详细说明见 [README_CLOUD_BUILD.md](README_CLOUD_BUILD.md)。
