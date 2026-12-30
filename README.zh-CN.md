# Tripo 批量导出 · 保留原名的 Tripo3D 模型批量下载工具

[下载 Windows x64 版](https://github.com/Qiulin-Huang/tripo-batch-export/releases/latest) · [中文主页](https://qiulin-huang.github.io/tripo-batch-export/zh/) · [使用指南](https://qiulin-huang.github.io/tripo-batch-export/zh/guide/) · [English](README.md)

**Tripo Batch Export 能把你在 Tripo Studio 里的模型批量下载为 GLB，保留工作台中的中文原名和编号。** 可以按名称筛选、看缩略图勾选模型，导出中断后接着下载剩余文件，无需 Tripo API Key。

这是一款独立开源的桌面工具，与 Tripo 官方无关联。导出仍受账号套餐、额度和模型权限限制。

![批量导出时的中文界面](docs/desktop-zh.png)

*图中模型为演示数据。*

## Windows 快速开始

1. 在 [发布页](https://github.com/Qiulin-Huang/tripo-batch-export/releases/latest) 下载 Windows x64 压缩包，将整个目录解压。
2. 双击 `启动中文版.cmd`，或直接打开 `TripoBatchExport.exe` 后选择中文和对应站点。请保留同目录的 `_internal` 文件夹。
3. 点 **打开浏览器**，在程序打开的专用 Edge 或 Chrome 窗口登录 Tripo。
4. 回到程序点 **扫描工作区**。先选两项，选择保存目录，点 **导出所选**。
5. 点 **打开目录** 查看模型、清单和离线缩略图索引。

便携版自带 Python 运行环境和 Playwright 驱动，需要电脑上已安装 Edge 或 Chrome。此版本未做代码签名，发布页同时提供压缩包的 SHA-256 校验文件。

## 怎样选模型

- 根据资产所在位置选择 [国内站](https://studio.tripo3d.com/workspace/generate) 或 [国际站](https://studio.tripo3d.ai/workspace/generate)。登录、验证码等步骤由你自己在浏览器里完成。
- 单击或按空格勾选，按住 Shift 连选，Ctrl+F 搜索。**全选当前结果** 包括滚动区域下面的匹配项。切换筛选条件会保留已勾选项，导出前会提醒你还有多少隐藏勾选。
- 扫描时程序会自动滚动工作台里的资产列表，并短暂等待可见的缩略图加载。图片暂时不可用的模型仍可按名称选择。导出时每个模型使用一个独立标签页，完成后自动关闭。批量操作期间，请保持专用浏览器打开，避免同时操作这个窗口。
- 点 **停止** 可结束本地操作，已经提交到网站的导出仍有可能完成。重新扫描并选择同一批次和同一目录即可继续。也可以筛选 **失败** 并重试。

## 导出后会得到什么

| 文件 | 内容 |
| --- | --- |
| `007-台灯.glb` | 保留模型原名和编号，替换文件系统不允许的字符。同名时自动追加 ` (2)`、` (3)`，不覆盖旧文件。 |
| `tripo-manifest.json` | 记录源模型编号、工作台原名、本地文件名、字节数、三角面数、SHA-256 和可读取的导出编号。 |
| `Tripo-*.html` | 每批生成一份可离线打开的索引，包含可用的缩略图、原名和处理结果。 |
| `.tripo.lock` | 用于保护并发写入的小文件，保留即可。 |

程序从「工作台 → 资产 → 我的资产」读取名称，分别核对详情页模型编号、导出框文件名和 GLB 格式，并接收这个标签页的下载。模型在工作台里的编号和导出后 GLB 内部的编号可能不同。程序不会根据下载时间和完成顺序猜测名称。

只有源编号匹配、本地文件结构正常且校验值一致时才跳过。如果你在 Studio 修改了模型但源编号没有变，请换一个目录导出新版本。请把清单和模型放在一起备份。缺少清单时程序会保留旧文件，可能再次下载并追加重名后缀。

## 常见问题

**怎样一次下载 Tripo 工作台的全部模型？** 扫描结束后清空搜索，筛选「全部模型」，点「全选当前结果」，核对数量后导出。只能导出已扫描到且你有权导出的模型。

**Tripo 导出的 GLB 变成一串随机文件名，能找回原名吗？** 旧文件本身不一定包含工作台原名。如果模型还在工作台，建议重新导出到新目录。[查看原名匹配和同名处理示例](https://qiulin-huang.github.io/tripo-batch-export/zh/guide/#names)。

**批量下载中断后会从头开始吗？** 将 `tripo-manifest.json` 与模型放在一起，重新选择同一批模型和目录。已通过校验的文件会跳过，未完成的单个文件会从头下载。[查看中断恢复方法](https://qiulin-huang.github.io/tripo-batch-export/zh/guide/#resume)。

## 隐私和限制

- 只用于你有权导出的模型。程序通过网页上的正常导出操作工作，遇到可识别的收费或升级提示时会停止。网站的套餐、额度和使用规则仍然适用。程序不会生成、发布、删除或修改云端模型。
- 登录由独立浏览器配置保存，无需提供 API Key、密码或复制 Cookie。配置、导出记录和缩略图保存在本机，分享电脑前请先在 Studio 登出。不要公开浏览器配置目录和自己的模型清单。
- 默认下载目录是用户主目录下的 `Downloads/Tripo`。Windows 的设置和浏览器配置保存在 `%LOCALAPPDATA%\TripoBatchExport`。macOS 和 Linux 路径见 [英文说明](README.md)。
- 首版支持简体中文和英文界面、工作台生成页可识别的自有模型卡片，以及自包含的 GLB 2.0。暂不处理收藏、其他导出格式、旧匿名文件的反向识别或网格修复。校验覆盖文件容器和几何引用，画面效果需要另行查看。
- 网络很慢时可能只扫到部分模型，可重新扫描。详情页打开失败会尝试再打开一次。提交过导出的项目不会自动重复提交。连续失败三次会停止。请检查登录状态、站点、弹窗和可用磁盘空间。如果网页改版，请在反馈中说明浏览器、界面语言和出错步骤，记得遮盖私人信息。

## 从源码运行

使用带 Tk 的 Python 3.10 或更高版本。创建并激活虚拟环境后，在仓库根目录运行以下命令。

```sh
python -m pip install .
python -m tripo_batch --language zh --site cn
```

没有安装 Edge 或 Chrome 时，可运行 `python -m playwright install chromium` 并在工具中选择 Chromium。当前实测平台为 Windows x64 和 Edge。其他系统需要目标文件系统支持硬链接。

运行 `python -m tripo_batch --check` 可以使用临时配置完成离线自检，无需登录。自动化测试与便携版构建方法见 [开发说明](README.md#test-and-build)。

我们在 Windows x64 上用 Edge 连接中国大陆站，实际验证了工作区扫描、两个模型的连续导出、原名匹配以及重复选择时的校验跳过。国际站目前只做了模拟测试。

## 许可

工具源码采用 [MIT 许可证](LICENSE)。模型的权利归各自权利人所有。

由 [Qiulin-Huang](https://github.com/Qiulin-Huang) 开源，OpenAI Codex 协助开发。
