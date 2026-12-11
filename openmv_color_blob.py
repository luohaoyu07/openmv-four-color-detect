# OpenMV Cam H7 四色块识别（仅视觉，不接云台）
# 实测固件：OpenMV4-H7 / 1.19.0 / v1.19-omv-r6 on 2023-04-07 / STM32H743
# 用 sensor API（老版），不用 v5 的 csi；官方 v5 的 openmv-py 协议不适用于本机
# 彩色 RGB565 上限是 QVGA 320x240（官方规格：512KB frame buffer），当前正是上限
#
# 2026-11-09 晚间重标（19:40）并实跑通过：
#   QVGA + 曝光手动锁 6000us + 关自动增益/白平衡
#   下午那套阈值绑定补光与当时摆位，晚间画面变化后绿/红/黄大量漏检，故按当前帧重采
#   四组 LAB 阈值由四个色块内缩 ROI 的 get_statistics 众数生成，各 ROI 标准差仅 0~4
#   -> 用窄阈值；黄色 b 下限 48 把白色高光(b≈2)排除，不再靠尺寸闸门兜底
#   一次 find_blobs 传四组阈值，blob.code() 位掩码分色（官方 multi_color_blob_tracking 做法）
#
# 输出：每个有效目标一行 CSV -> found,color,cx,cy,pixels,w,h,fps
# 云台接入时只需把 report() 里的 print 换成 UART 打包，识别主体不动

import sensor, image, time

NAMES = ("GREEN", "RED", "CYAN", "YELLOW")
# 顺序即 code() 位掩码：1 / 2 / 4 / 8
THS = [
    (50, 78, -72, -38, 20, 50),     # GREEN  mode (63,-55,35)
    (30, 62, 42, 76, 16, 50),       # RED    mode (44,58,33)
    (58, 86, -40, -6, -46, -18),    # CYAN   mode (72,-22,-33)
    (65, 100, -26, 14, 48, 108),    # YELLOW mode (87,-6,78)，b 下限排白
]
COLORS = [(0, 255, 0), (255, 0, 0), (0, 255, 255), (255, 255, 0)]
CODE_INDEX = {1: 0, 2: 1, 4: 2, 8: 3}

EXPOSURE_US = 6000              # 曝光扫描工作点：命中最多、L 众数未过曝
W_MIN, W_MAX = 25, 80           # 目标宽
H_MIN, H_MAX = 25, 80           # 目标高
PIXELS_MIN = 500                # 连通像素下限
RATIO_MIN, RATIO_MAX = 0.6, 1.7 # 宽高比
FIND_PIXELS = 100               # find_blobs 初筛
FIND_AREA = 100

sensor.reset()
sensor.set_pixformat(sensor.RGB565)
sensor.set_framesize(sensor.QVGA)          # 320x240，彩色上限
sensor.skip_frames(time = 2000)
sensor.set_auto_gain(False)                # 颜色识别必须关，否则阈值漂移
sensor.set_auto_whitebal(False)
sensor.set_auto_exposure(False, exposure_us = EXPOSURE_US)
sensor.skip_frames(time = 500)
# sensor.set_vflip(True)                  # 板子倒装时打开

clock = time.clock()

DIAG = True
if DIAG:
    d = sensor.snapshot()
    print("DIAG frame", d.width(), d.height(), "exposure", sensor.get_exposure_us())
    print("DIAG thresholds", THS)
    print("DIAG raw_hits", len(d.find_blobs(THS,
          pixels_threshold = FIND_PIXELS, area_threshold = FIND_AREA, merge = False)))

def report(found, color, cx, cy, pixels, w, h):
    # 固定输出格式；接云台时这里替换成 UART 打包即可
    print("%d,%s,%d,%d,%d,%d,%d,%.1f" % (found, color, cx, cy, pixels, w, h, clock.fps()))

while True:
    clock.tick()
    img = sensor.snapshot()

    # 一次调用传四组阈值；merge=False 保证 code() 只有一位
    blobs = img.find_blobs(THS,
                           pixels_threshold = FIND_PIXELS,
                           area_threshold = FIND_AREA,
                           merge = False)

    # 先过滤、后绘制：官方论坛明确「画完再调 find_blobs 会出错」
    accepted = []
    for b in blobs:
        w = b.w()
        h = b.h()
        px = b.pixels()
        ratio = w / h if h else 0
        if not (W_MIN <= w <= W_MAX and H_MIN <= h <= H_MAX):
            continue
        if px < PIXELS_MIN or not (RATIO_MIN <= ratio <= RATIO_MAX):
            continue
        idx = CODE_INDEX.get(b.code(), -1)
        if idx < 0:
            continue
        accepted.append((idx, b))

    if not accepted:
        report(0, "-", 0, 0, 0, 0, 0)
        continue

    for idx, b in accepted:
        img.draw_rectangle(b.rect(), color = COLORS[idx], thickness = 2)
        img.draw_cross(b.cx(), b.cy(), color = (255, 255, 255), thickness = 1)
        img.draw_string(b.x() + 2, b.y() + 2, NAMES[idx], color = COLORS[idx])
        report(1, NAMES[idx], b.cx(), b.cy(), b.pixels(), b.w(), b.h())

# 边界：阈值绑定 2026-11-09 晚间光照、曝光 6000 和当前摆位；换灯光/物距/摆位必须重采。
# 窄阈值抗背景能力强但余量小，若后续帧间仍漂移，优先复查曝光是否又被改成自动。
