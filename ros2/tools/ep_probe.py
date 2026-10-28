"""Read-only RoboMaster EP link probe.

Connects with the vendored SDK, prints version / battery / ToF / pose / attitude, and exits. It never
calls drive_speed, so the wheels do not move. Use it as the first hardware check before starting the stack.

  python3 ep_probe.py [--conn auto|rndis|ap|sta] [--ip 192.168.42.2] [--sn SN] [--duration 5]

Run it where the SDK and its dependencies are installed (the board, or a container built from the image).
"""
import argparse
import os
import socket
import time


def ap_reachable(timeout=0.5):
    try:
        s = socket.create_connection(("192.168.2.1", 20020), timeout=timeout)
        s.close()
        return True
    except OSError:
        return False


def pick(conn):
    if conn != "auto":
        return conn
    if os.path.exists("/sys/class/net/usb0"):
        return "rndis"
    if ap_reachable():
        return "ap"
    return "sta"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--conn", choices=("auto", "rndis", "ap", "sta"), default="auto")
    ap.add_argument("--ip", default="", help="fixed robot IP for sta mode")
    ap.add_argument("--sn", default="", help="robot serial number when several are reachable")
    ap.add_argument("--duration", type=float, default=5.0)
    args = ap.parse_args()

    conn = pick(args.conn)
    print(f"probe: conn={conn} ip={args.ip or '-'} sn={args.sn or '-'} (read-only, no drive command)")

    from robomaster import config as rm_config
    from robomaster import conn as rm_conn
    from robomaster import robot as rm_robot

    if args.ip:
        rm_config.ROBOT_IP_STR = args.ip
    selected = {"ap": rm_conn.CONNECTION_WIFI_AP,
                "sta": rm_conn.CONNECTION_WIFI_STA,
                "rndis": rm_conn.CONNECTION_USB_RNDIS}.get(conn, conn)

    data = {"pos": None, "atti": None, "imu": None, "tof": None, "bat": None}

    r = rm_robot.Robot()
    try:
        if not r.initialize(conn_type=selected, sn=args.sn or None):
            print("FAIL initialize returned False (robot off / wrong mode / wrong IP)")
            return 1
        print("version:", r.get_version())
        r.chassis.sub_position(cs=0, freq=10, callback=lambda v: data.__setitem__("pos", v))
        r.chassis.sub_attitude(freq=10, callback=lambda v: data.__setitem__("atti", v))
        try:
            r.chassis.sub_imu(freq=10, callback=lambda v: data.__setitem__("imu", v))
        except Exception as e:  # noqa: BLE001
            print("IMU unavailable:", e)
        try:
            r.sensor.sub_distance(freq=10, callback=lambda v: data.__setitem__("tof", v))
        except Exception as e:  # noqa: BLE001
            print("ToF unavailable:", e)
        try:
            r.battery.sub_battery_info(freq=1, callback=lambda v: data.__setitem__("bat", v))
        except Exception as e:  # noqa: BLE001
            print("Battery unavailable:", e)

        end = time.time() + max(1.0, args.duration)
        while time.time() < end:
            time.sleep(0.5)
            print(f"pos={data['pos']} atti={data['atti']} imu={data['imu']} tof_mm={data['tof']} batt={data['bat']}%")
        return 0
    finally:
        try:
            r.close()
        except Exception:  # noqa: BLE001
            pass
        print("probe done; no drive command was sent")


if __name__ == "__main__":
    raise SystemExit(main())
