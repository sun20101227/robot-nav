"""Connection-type constants, mirroring robomaster.conn for the test double."""
CONNECTION_USB_RNDIS = "rndis"
CONNECTION_WIFI_AP = "ap"
CONNECTION_WIFI_STA = "sta"


def scan_robot_ip(user_sn=None, timeout=3.0):
    """Test double: pretend the EP answers the UDP discovery at a fixed address."""
    return "10.0.0.2"
