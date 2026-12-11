# OpenMV 实时预览 + 四色识别同色框（PC 侧独立窗口）
# 依赖：pyserial / opencv-python / numpy（本机 cv2.imshow 已实测可弹窗）
# 退出：窗口内按 Q 或 ESC，或由 wb 停后台任务；**无自动超时**（本人 2026-11-09 17:04 要求）
# 退出时向板子发 Ctrl-C 停止取流；不往板子 SD 卡写任何文件，不覆盖 main.py
#
# 第四轮（本人 2026-11-09 选 A）：窗口里叠加识别框
#   - 板子端每帧跑一次四色 find_blobs + 尺寸闸门，检测结果用 D| 行随帧一起传
#   - **板子端压缩前不画框**，否则会污染下一帧的颜色检测（官方论坛的坑）
#   - PC 侧解码后按检测结果画「同种颜色」的框：绿块绿框 / 红块红框 / 青块青框 / 黄块黄框
#   - 只画通过闸门的目标，没框 = 没识别到，可直接据此判断
#
# 第五轮（2026-11-09 19:40 晚间重标）：下午阈值换光照后漂掉，四色按当前帧重采为窄阈值
#   - 黄色 b 下限 48 排除白色高光，不再靠尺寸闸门兜底；尺寸闸门同步放宽
#   - 与 openmv_color_blob.py 的 THS / 闸门保持一致，两处改动必须成对
#
# 延迟修复（保留）：一轮拆完 pending 全部行、多帧只显示最后一帧、JPEG 边界校验丢弃坏帧
# 第六轮（2026-11-09 22:23 本人批准）：串口异常自动重连——瞬断/拔线重插后窗口不退出，自动重新注入取流循环

import base64
import time

import cv2
import numpy as np
import serial

PORT = "COM8"
BAUD = 115200
SCALE = 2
W, H = 320, 240
BAR = 42

# PC 侧是 BGR；顺序与板子端 THS 一致：GREEN / RED / CYAN / YELLOW
NAMES = ("GREEN", "RED", "CYAN", "YELLOW")
BGR_COLORS = [(0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255)]

BOARD_CODE = """import sensor, image, time, ubinascii
THS = [(50,78,-72,-38,20,50),(30,62,42,76,16,50),(58,86,-40,-6,-46,-18),(65,100,-26,14,48,108)]
CODE_INDEX = {1:0, 2:1, 4:2, 8:3}
sensor.reset()
sensor.set_pixformat(sensor.RGB565)
sensor.set_framesize(sensor.QVGA)
sensor.skip_frames(time=2000)
sensor.set_auto_gain(False)
sensor.set_auto_whitebal(False)
sensor.set_auto_exposure(False, exposure_us=6000)
sensor.skip_frames(time=500)
n = 0
while True:
    t0 = time.ticks_ms()
    im = sensor.snapshot()
    blobs = im.find_blobs(THS, pixels_threshold=100, area_threshold=100, merge=False)
    dets = []
    for b in blobs:
        w = b.w()
        h = b.h()
        px = b.pixels()
        r = w / h if h else 0
        if not (25 <= w <= 80 and 25 <= h <= 80):
            continue
        if px < 500 or not (0.6 <= r <= 1.7):
            continue
        idx = CODE_INDEX.get(b.code(), -1)
        if idx < 0:
            continue
        dets.append((idx, b.x(), b.y(), w, h))
    s = ubinascii.b2a_base64(im.compress(quality=35).bytearray()).decode().strip()
    print('F|BEGIN', n, time.ticks_diff(time.ticks_ms(), t0))
    for d in dets:
        print('D|%d,%d,%d,%d,%d' % d)
    print('D|END')
    for i in range(0, len(s), 240):
        print('F|' + s[i:i+240])
    print('F|END', n)
    n = n + 1
    time.sleep_ms(100)
"""

WIN = "OpenMV LIVE - press Q / ESC to quit"


def main():
    ser = serial.Serial()

    def open_board(max_wait_s=90):
        # USB 瞬时重枚举或拔线重插后复用同一流程：关旧口、等设备回来、重新注入取流循环
        deadline = time.time() + max_wait_s
        tries = 0
        while time.time() < deadline:
            tries += 1
            try:
                if ser.is_open:
                    ser.close()
                ser.port = PORT
                ser.baudrate = BAUD
                ser.timeout = 0.05
                ser.write_timeout = 5
                ser.open()
                ser.dtr = True
                ser.rts = True
                time.sleep(0.4)
                ser.write(b"\x03")
                time.sleep(0.6)
                ser.reset_input_buffer()
                ser.write(b"\x05")
                time.sleep(0.3)
                ser.write(BOARD_CODE.encode("utf-8"))
                time.sleep(0.25)
                ser.write(b"\x04")
                return tries
            except (serial.SerialException, OSError):
                try:
                    ser.close()
                except Exception:
                    pass
                time.sleep(1.0)
        return 0

    if not open_board():
        print("BOARD_UNREACHABLE", flush=True)
        return

    cv2.namedWindow(WIN, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(WIN, W * SCALE, H * SCALE + BAR)
    blank = np.zeros((H * SCALE + BAR, W * SCALE, 3), np.uint8)
    cv2.imshow(WIN, blank)
    cv2.waitKey(1)

    shown = 0
    best_sharp = -1.0
    best_frame = -1
    buf = []
    collecting = False
    cur_n = -1
    cur_cost = -1
    cur_dets = []
    dropped = 0
    bad_frames = 0
    pending = ""
    t_last = time.time()
    fps = 0.0

    print("PREVIEW_READY no_auto_timeout=1 overlay=1", flush=True)
    try:
        while True:
            key = cv2.waitKey(1) & 0xFF
            if key in (27, ord("q")):
                break

            try:
                if ser.in_waiting:
                    pending += ser.read(ser.in_waiting).decode("utf-8", "replace")
            except (serial.SerialException, OSError) as exc:
                print("SERIAL_DROP %s" % type(exc).__name__, flush=True)
                tries = open_board()
                if not tries:
                    print("RECONNECT_FAILED", flush=True)
                    break
                pending = ""
                buf = []
                collecting = False
                cur_dets = []
                print("RECONNECT_OK tries=%d" % tries, flush=True)
                continue

            lines = []
            while "\n" in pending:
                ln, pending = pending.split("\n", 1)
                lines.append(ln.strip())

            if len(pending) > 60000:
                pending = ""
                buf = []
                collecting = False

            candidate = None
            for line in lines:
                if line.startswith("F|BEGIN"):
                    buf = []
                    collecting = True
                    cur_dets = []
                    parts = line.split()
                    cur_n = int(parts[1]) if len(parts) > 1 else -1
                    cur_cost = int(parts[2]) if len(parts) > 2 else -1
                elif line.startswith("F|END"):
                    collecting = False
                    if buf:
                        if candidate is not None:
                            dropped += 1
                        candidate = ("".join(buf), cur_n, cur_cost, list(cur_dets))
                    buf = []
                elif line.startswith("D|END"):
                    pass
                elif line.startswith("D|"):
                    bits = line[2:].split(",")
                    if len(bits) == 5:
                        try:
                            cur_dets.append(tuple(int(v) for v in bits))
                        except ValueError:
                            pass
                elif collecting and line.startswith("F|"):
                    buf.append(line[2:])

            if candidate is None:
                continue

            b64, cam_n, cam_cost, dets = candidate
            try:
                data = base64.b64decode(b64)
                if not (data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9")):
                    raise ValueError("jpeg boundary")
                img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    raise ValueError("decode failed")
            except Exception:
                bad_frames += 1
                continue

            shown += 1
            if shown == 1:
                print("RES %dx%d jpeg_bytes=%d" % (img.shape[1], img.shape[0], len(data)), flush=True)
            now = time.time()
            fps = 1.0 / max(0.001, now - t_last)
            t_last = now
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            if sharp > best_sharp:
                best_sharp = sharp
                best_frame = cam_n

            big = cv2.resize(img, (img.shape[1] * SCALE, img.shape[0] * SCALE), interpolation=cv2.INTER_LINEAR)

            # 同色框只画通过闸门的目标；没框即没识别到
            for idx, x, y, w, h in dets:
                c = BGR_COLORS[idx] if 0 <= idx < 4 else (255, 255, 255)
                label = NAMES[idx] if 0 <= idx < 4 else "?"
                X, Y = x * SCALE, y * SCALE
                cv2.rectangle(big, (X, Y), (X + w * SCALE, Y + h * SCALE), c, 2)
                cv2.putText(big, label, (X + 2, max(14, Y - 5)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.45, c, 1, cv2.LINE_AA)

            view = np.vstack([big, np.full((BAR, big.shape[1], 3), 28, np.uint8)])
            cv2.putText(view, "cam %d  fps %.1f  DETECTED %d  sharp %.0f  BEST %.0f@%d  drop %d  cam %dms" % (cam_n, fps, len(dets), sharp, best_sharp, best_frame, dropped, cam_cost), (10, big.shape[0] + 17), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (255, 255, 255), 1, cv2.LINE_AA)
            cv2.putText(view, "same-color box = detected | no box = missed | Q/ESC quit | queue %d" % len(pending), (10, big.shape[0] + 36), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (150, 225, 150), 1, cv2.LINE_AA)
            cv2.imshow(WIN, view)

            if shown % 10 == 1:
                print("cam %d shown %d det %d [%s] fps %.1f drop %d bad %d queue %d camcost %d" % (cam_n, shown, len(dets), ",".join(NAMES[d[0]] if 0 <= d[0] < 4 else "?" for d in dets), fps, dropped, bad_frames, len(pending), cam_cost), flush=True)
    finally:
        try:
            ser.write(b"\x03")
            time.sleep(0.2)
        except Exception:
            pass
        try:
            ser.close()
        except Exception:
            pass
        cv2.destroyAllWindows()
        print("PREVIEW_CLOSED shown=%d best_sharp=%.2f@%d drop=%d bad=%d" % (shown, best_sharp, best_frame, dropped, bad_frames), flush=True)


if __name__ == "__main__":
    main()
