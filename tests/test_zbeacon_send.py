"""Unit tests for ZBeacon send resilience (no suicide on transient network errors)."""
import errno
import logging
import socket
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

# Allow import on hosts without pyzmq / netifaces installed
sys.modules.setdefault("zmq", MagicMock())
sys.modules.setdefault("zmq.green", MagicMock())
sys.modules.setdefault("netifaces", MagicMock())
sys.modules.setdefault("netaddr", MagicMock())

sys.path.append("../")
from pyre_gevent.zbeacon import ZBeacon, _SEND_WARN_INTERVAL, _TRANSIENT_SEND_ERRNOS


class ZBeaconSendTest(unittest.TestCase):
    def _make_beacon(self):
        beacon = ZBeacon.__new__(ZBeacon)
        beacon.udpsock = Mock()
        beacon.transmit = b"ZRE"
        beacon.broadcast_address = "192.168.1.255"
        beacon.port_nbr = 5670
        beacon.terminated = False
        beacon.udp_ready = True
        beacon._last_send_warn_at = 0.0
        beacon._send_warn_suppressed = 0
        return beacon

    def test_transient_errnos_include_portable_values(self):
        self.assertIn(errno.ENETDOWN, _TRANSIENT_SEND_ERRNOS)
        self.assertIn(errno.ENETUNREACH, _TRANSIENT_SEND_ERRNOS)

    def test_send_beacon_keeps_alive_on_enetdown(self):
        beacon = self._make_beacon()
        err = OSError("Network is down")
        err.errno = errno.ENETDOWN
        beacon.udpsock.sendto.side_effect = err

        beacon.send_beacon()

        self.assertFalse(beacon.terminated)

    def test_send_beacon_keeps_alive_on_other_oserror(self):
        beacon = self._make_beacon()
        err = OSError("Other error")
        err.errno = errno.EPERM
        beacon.udpsock.sendto.side_effect = err

        beacon.send_beacon()

        self.assertFalse(beacon.terminated)

    def test_send_beacon_keeps_alive_on_socket_error(self):
        beacon = self._make_beacon()
        beacon.udpsock.sendto.side_effect = socket.error("send failed")

        beacon.send_beacon()

        self.assertFalse(beacon.terminated)

    def test_send_beacon_rate_limits_repeated_warnings(self):
        beacon = self._make_beacon()
        err = OSError("Network is unreachable")
        err.errno = errno.ENETUNREACH
        beacon.udpsock.sendto.side_effect = err

        with patch("pyre_gevent.zbeacon.logger") as mock_logger:
            with patch("pyre_gevent.zbeacon.time.monotonic", side_effect=[10.0, 10.5, 11.0]):
                beacon.send_beacon()
                beacon.send_beacon()
                beacon.send_beacon()

            self.assertEqual(mock_logger.warning.call_count, 1)
            self.assertEqual(beacon._send_warn_suppressed, 2)

    def test_send_beacon_logs_again_after_interval_with_suppressed_count(self):
        beacon = self._make_beacon()
        err = OSError("Network is unreachable")
        err.errno = errno.ENETUNREACH
        beacon.udpsock.sendto.side_effect = err

        with patch("pyre_gevent.zbeacon.logger") as mock_logger:
            with patch(
                "pyre_gevent.zbeacon.time.monotonic",
                side_effect=[10.0, 10.5, 10.0 + _SEND_WARN_INTERVAL],
            ):
                beacon.send_beacon()
                beacon.send_beacon()
                beacon.send_beacon()

            self.assertEqual(mock_logger.warning.call_count, 2)
            second_msg = mock_logger.warning.call_args_list[1][0][0]
            self.assertIn("1 similar warnings suppressed", second_msg)
            self.assertEqual(beacon._send_warn_suppressed, 0)

    def test_send_beacon_resets_rate_limit_after_success(self):
        beacon = self._make_beacon()
        err = OSError("Network is unreachable")
        err.errno = errno.ENETUNREACH

        with patch("pyre_gevent.zbeacon.logger") as mock_logger:
            with patch("pyre_gevent.zbeacon.time.monotonic", return_value=10.0):
                beacon.udpsock.sendto.side_effect = err
                beacon.send_beacon()
                beacon.udpsock.sendto.side_effect = None
                beacon.send_beacon()
                beacon.udpsock.sendto.side_effect = err
                beacon.send_beacon()

            self.assertEqual(mock_logger.warning.call_count, 2)
            self.assertEqual(beacon._last_send_warn_at, 10.0)
            self.assertEqual(beacon._send_warn_suppressed, 0)


if __name__ == "__main__":
    logging.basicConfig(level=logging.CRITICAL)
    unittest.main()
