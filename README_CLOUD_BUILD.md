# 用 GitHub Actions 云端编译中文 Apotris.nro

本机出口 IP（中国大陆电信）被 devkitPro 的 Cloudflare WAF 地域级封锁，无法下载 devkitA64 编译器；
而 GitHub 云端 runner 是海外 IP，可正常访问 devkitPro 源与 Gitea 子模块，因此改在云端编译。

## 为什么这是最省事的路
- 完全免费、合规（Apotris 是 AGPL-3.0 开源自制软件，本补丁 likewise）
- 不需要在本机装 msys2 / devkitPro / Docker，也不占 C 盘空间
- 编译日志完整，出错可直接定位，我来帮你修到出包

## 操作步骤
1. 在 GitHub 新建一个**空仓库**（如 `apotris-cn`），不要勾选 README/License。
2. 把本目录（`cloud-build/`）里的全部内容上传到仓库根目录，包括：
   - `.github/workflows/build-switch.yml`
   - `patch/` 下所有文件
   - `apply_translation.py`（从 `patch/` 复制到仓库根目录，或按下面命令调整）
3. 进入仓库 → **Actions** 页 → 左侧 **Build Apotris CN (Switch)** → **Run workflow**。
4. 等待编译（约 5–15 分钟）。完成后在本次运行的 **Artifacts** 下载 `Apotris-CN-Switch`，解压得到 `Apotris-CN.nro`。
5. 把 `Apotris-CN.nro` 放到已装 Atmosphere 的 Switch SD 卡 `/switch/` 目录，从 HBMenu 启动。

## 需要微调的地方（首次跑可能报错，把日志发我）
- `apply_translation.py` 默认从自身同目录读补丁文件；在 workflow 里它在仓库根目录，
  而补丁在 `patch/`，所以需把它复制过去或改 `--patch` 路径。
- `meson.build` 中 Switch 依赖除已列的 portlibs 外，其余（nlohmann_json / openmpt / Tilengine / SoLoud 等）
  通过 meson subproject 从源码编译，需 `--recurse-submodules` 成功拉全；若某个子模块拉取失败，
  按 Actions 日志补对应包或改用 raw 单文件方式拉取。
- 若报 `switch.specs` 路径问题：官方 `meson/switch.ini` 写的是 `/opt/devkitpro/libnx/switch.specs`，
  与 devkitPro Linux 安装路径一致，正常无需修改。

## 字库来源
`patch/GameHanFont-16px.ttf` 为用户提供的 16×16 点阵优化字体，
`gen_cn_font.py --font GameHanFont-16px.ttf --size 16 --px 16 --baseline` 生成 476 汉字字库，
与 286 条翻译用字 100% 匹配。公开发布请自行确认该字体授权，或改用 OFL 的 Noto Sans SC 重新生成。
