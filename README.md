# OpenMV 四色块识别：标定方法与实跑记录

一块 OpenMV Cam H7 同时识别绿、红、青、黄四个色块，输出每个目标的颜色、质心坐标与像素数；
配套 PC 端实时预览窗口与录制脚本。本仓库只收录自写脚本、方法与实跑记录，
不含任何第三方文档、源码、二进制、密钥与现场数据。

## 这个项目做什么

把四个发光色块摆在镜头前，板子每帧跑一次 `find_blobs`，把通过闸门的目标以
`found,color,cx,cy,pixels,w,h,fps` 的 CSV 行从串口打出来。PC 端另有两个脚本：
一个把板子回传的 JPEG 帧解码成 OpenCV 窗口并叠加同色识别框，一个在窗口里手动起停录制 mp4。

整条链路零写入 SD 卡、不依赖 OpenMV IDE，靠串口 REPL 粘贴模式注入板端循环。

## 为什么有用

颜色识别的难点不在调阈值，在判断"识别不到"时到底是阈值、光照还是画面本身出了问题。
本仓库把三件事写清楚：

1. 阈值必须现场采，且绑定当次的光照、曝光与摆位；换环境照搬旧值会大面积漏检。
2. 先确认画面里真的有彩色像素，再谈阈值——把"没检出"归因阈值太窄是常见误判。
3. 发光色块的 LAB 标准差只有 0–4，宽阈值会把背景一起包进来；窄阈值反而一次干净。

## 如何开始

1. micro-USB 接板子，Windows 枚举出串口与 U 盘两个设备，记下 COM 号。
2. 打开串口（115200 / 8N1，DTR 与 RTS 都置位），先发 Ctrl-C 打断板上正在跑的 main.py。
3. Ctrl-E 进粘贴模式，贴入 `openmv_color_blob.py` 全文，Ctrl-D 执行，采 print。
4. PC 端预览或录制：改 `openmv_live_preview.py` / `openmv_record.py` 顶部的 `PORT`，
   再用 `python openmv_live_preview.py` 启动；窗口内 Q / ESC 退出，R 或右上角按钮起停录制。

依赖：板端固件 1.19.0（`sensor` 老 API，官方 v5 的 openmv-py 协议不适用于本机）；
PC 端 Python 3 + OpenCV + numpy + pyserial。

## 目录

```
README.md
LICENSE.txt          双许可说明
LICENSE-MIT.txt      代码许可全文
.gitignore
openmv_color_blob.py     板端识别主体
openmv_live_preview.py   PC 端实时预览 + 同色识别框
openmv_record.py         PC 端预览 + 手动录制
docs/assets/             实跑结果截图
```

## 实测结果

- 识别主体上板实跑：364 行 CSV，四色各 91 行，零漏检，约 26 FPS，坐标帧间几乎不动。
- 预览回传：约 6.9–7.2 FPS 全程稳定无衰减；叠加同色框后约 5.9 FPS。
- 阈值标定：四组 LAB 阈值由四个色块内缩 ROI 的 `get_statistics` 众数生成，
  窄阈值试跑 4 个候选 4 个全接受、零误检。

## 适用边界（先读这段再复现）

- **阈值绑定 2026-11-09 晚间光照、曝光 6000 µs 和当时摆位**。换灯光、换物距、挪过色块都必须重采，
  否则会像当晚重标前那样绿/红/黄大量漏检。
- **未接云台**。输出是 CSV 文本行；接云台时把 `report()` 里的 print 换成 UART 打包即可，识别主体不动。
- **旋转框与旋转不变量闸门只做了 API 实测、没写进脚本**。这版固件原生有 `corners()` /
  `min_corners()` / `rotation_deg()`；`rect()` 是轴对齐外接矩形，目标倾斜后 `w()`/`h()` 会膨胀，
  实测从 44–61 px 涨到 63–76 px，已贴近闸门上限 80。正确做法是把尺寸闸门换成 `pixels()`
  这类旋转不变量，否则再斜一点真目标会被误杀。
- **录制产物是 mp4v（MPEG-4 Part 2）编码**，Windows 自带播放器与浏览器 HTML5 都不解码这个编码，
  会报"文件系统错误"。要播放或上传需先转 H.264。

## 参与贡献

欢迎外部贡献。发现错误、补充遗漏的机制、改进脚本，都可以提 issue 或 pull request。

- 提 issue 前先搜一遍已有 issue，避免重复。
- 提 pull request 前请说明改动针对的是哪个具体问题。
- 本仓库是个人实践记录，issue 与 pull request 不保证及时回复。

## 许可

代码 MIT，文档 CC BY 4.0，署名：罗皓宇（luohaoyu07）。详见 `LICENSE.txt`。
