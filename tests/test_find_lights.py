"""Run with QT_QPA_PLATFORM=offscreen PYTHONPATH=src python -m unittest discover -s tests."""
import asyncio
import os
import socket
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication
from zeroconf import ServiceStateChange

from config import DeviceConfig
from core.discovery import KeyLightDiscovery
from core.service import KeyLightService, LightInfo, LightRefused, NotALight, ProbeError
from ui.main_window import KeyLightController
from ui.widgets import add_light_dialog
from ui.widgets.add_light_dialog import AddLightDialog
from ui.widgets.keylight_widget import KeyLightWidget

INFO = b'{"productName":"Elgato Key Light","serialNumber":"ab-12:34","displayName":""}'


def http(body, status=b"200 OK"):
    return b"HTTP/1.1 %s\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s" % (status, len(body), body)


class ProbeTests(unittest.IsolatedAsyncioTestCase):
    async def serve(self, reply):
        async def handle(reader, writer):
            await reader.readline()
            if reply is None:  # drop the request with a TCP reset
                sock = writer.get_extra_info("socket")
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            else:
                writer.write(reply)
                await writer.drain()
            writer.close()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        self.addCleanup(server.close)
        return server.sockets[0].getsockname()[1]

    async def test_identifies_light(self):
        info = await KeyLightService().probe("127.0.0.1", await self.serve(http(INFO)))
        self.assertEqual((info.mac_address, info.name), ("AB1234", "Elgato Key Light 1234"))

    async def test_reset_connection_is_reported_as_refused(self):
        with self.assertRaises(LightRefused):
            await KeyLightService().probe("127.0.0.1", await self.serve(None))

    async def test_other_devices_are_not_lights(self):
        for reply in (http(b"<html>"), http(b"{}"), http(b"[]"), http(b"", b"404 Not Found")):
            with self.subTest(reply=reply), self.assertRaises(NotALight):
                await KeyLightService().probe("127.0.0.1", await self.serve(reply))

    async def test_nothing_listening(self):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        with self.assertRaises(ProbeError) as caught:
            await KeyLightService().probe("127.0.0.1", port)
        self.assertNotIsInstance(caught.exception, (LightRefused, NotALight))


class DialogTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    async def submit(self, text, result, validate=None):
        service = Mock()

        async def probe(ip):
            if isinstance(result, Exception):
                raise result
            return result

        service.probe = probe
        dialog = AddLightDialog(service, validate=validate)
        self.addCleanup(dialog.deleteLater)
        dialog.ip_input.setText(text)
        dialog.check()
        if dialog._task:
            self.assertFalse(dialog.add_button.isEnabled())
            await dialog._task
        self.app.processEvents()
        return dialog

    async def test_errors_keep_dialog_open(self):
        light = LightInfo("192.0.2.1", 9123, "Light", "A")
        cases = [
            ("not-an-ip", light, None, add_light_dialog.INVALID),
            ("192.0.2.1", ProbeError(), None, add_light_dialog.NO_REPLY),
            ("192.0.2.1", LightRefused(), None, add_light_dialog.REFUSED),
            ("192.0.2.1", NotALight(), None, add_light_dialog.NOT_A_LIGHT),
            ("192.0.2.1", light, lambda info: "duplicate", "duplicate"),
        ]
        for text, result, validate, message in cases:
            with self.subTest(message=message):
                dialog = await self.submit(text, result, validate)
                self.assertEqual(dialog.message.text(), message)
                self.assertIsNone(dialog.info)
                self.assertTrue(dialog.add_button.isEnabled())

    async def test_success_returns_light(self):
        light = LightInfo("192.0.2.1", 9123, "Light", "A")
        dialog = await self.submit(" 192.0.2.1 ", light)
        self.assertIs(dialog.info, light)
        self.assertEqual(dialog.result(), AddLightDialog.Accepted)


class DiscoveryTests(unittest.TestCase):
    def test_updated_service_is_looked_up_again(self):
        with patch("core.discovery.Zeroconf"):
            discovery = KeyLightDiscovery()
        seen = []
        discovery.mac_fetch_requested.connect(seen.append)
        zeroconf = Mock()
        zeroconf.get_service_info.return_value.port = 9123
        zeroconf.get_service_info.return_value.addresses_by_version.return_value = [bytes([192, 0, 2, 9])]
        for change in (ServiceStateChange.Added, ServiceStateChange.Updated, ServiceStateChange.Removed):
            discovery._on_service_state_change(zeroconf, "_elg._tcp.local.", "Light._elg._tcp.local.", change)
        self.assertEqual([d["ip"] for d in seen], ["192.0.2.9", "192.0.2.9"])


class WindowTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.refresh = Mock()
        for patcher in (
            patch.dict(os.environ, {"XDG_CONFIG_HOME": directory.name}),
            patch("core.discovery.Zeroconf"),
            patch("core.discovery.ServiceBrowser"),
            patch.object(KeyLightController, "_start_api_transports"),
            patch.object(KeyLightWidget, "update_from_device", self.refresh),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.window = self.make_window()

    def make_window(self):
        window = KeyLightController()
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.manual_poll_timer.stop)
        return window

    def found(self, name, ip, mac, **extra):
        self.window.add_keylight({"name": name, "ip": ip, "port": 9123, "mac_address": mac, **extra})

    def shown(self, window=None):
        window = window or self.window
        self.assertEqual(window.keylights, [w.keylight for w in window.keylight_widgets])
        return [(kl.mac_address, kl.ip) for kl in window.keylights]

    def test_light_is_followed_to_new_address(self):
        self.found("Left", "192.0.2.1", "A")
        self.refresh.reset_mock()
        self.found("Left", "192.0.2.2", "A")
        self.assertEqual(self.shown(), [("A", "192.0.2.2")])
        self.refresh.assert_called_once()

    def test_old_address_reused_by_another_light(self):
        self.found("Left", "192.0.2.1", "A")
        self.found("Right", "192.0.2.1", "B")
        self.found("Left", "192.0.2.2", "A")
        self.assertEqual(self.shown(), [("A", "192.0.2.2"), ("B", "192.0.2.1")])

    def test_placeholder_id_is_replaced(self):
        self.found("Left", "192.0.2.1", "IP_192_0_2_1")
        self.found("Left", "192.0.2.1", "A")
        self.found("Left", "192.0.2.2", "IP_192_0_2_2")
        self.assertEqual(self.shown(), [("A", "192.0.2.2")])

    async def test_reading_lights_writes_nothing_even_with_sync_on(self):
        self.window.brightness_sync_enabled = True
        brightness = {"192.0.2.1": 20, "192.0.2.2": 80}

        async def fetch(light):
            return {"lights": [{"on": 1, "brightness": brightness[light.ip], "temperature": 344}]}

        self.window.service.fetch_light_state = fetch
        self.found("Left", "192.0.2.1", "A")
        self.found("Right", "192.0.2.2", "B")
        for widget in self.window.keylight_widgets:
            self.assertIsNone(widget.pending_update)  # added, state not read yet
            await widget._update_from_device_async()
        self.assertEqual([w.brightness_label.text() for w in self.window.keylight_widgets], ["20%", "80%"])
        self.assertEqual([w.pending_update for w in self.window.keylight_widgets], [None, None])
        self.assertEqual(self.window.pending_sync_updates, {})

    def test_empty_state(self):
        self.assertFalse(self.window.empty_state.isHidden())
        self.found("Left", "192.0.2.1", "A")
        self.assertTrue(self.window.empty_state.isHidden())

    async def test_manual_light_is_saved_loaded_and_removed(self):
        self.window._save_manual_light(LightInfo("192.0.2.5", 9123, "Desk", "M"))
        self.assertTrue(self.window.empty_state.isHidden())
        with patch.object(KeyLightController, "poll_manual_lights"):
            reopened = self.make_window()
            reopened.load_manual_lights()
        self.assertEqual(self.shown(reopened), [("M", "192.0.2.5")])
        self.window.remove_manual_light(self.window.keylight_widgets[0])
        self.assertEqual(self.shown(), [])
        self.assertFalse(self.window.empty_state.isHidden())
        self.assertEqual(DeviceConfig().get_manual_lights(), {})

    def test_light_found_both_ways_is_shown_once(self):
        self.window._save_manual_light(LightInfo("192.0.2.5", 9123, "Desk", "M"))
        self.found("Elgato Key Light 1", "192.0.2.6", "M")
        self.assertEqual(self.shown(), [("M", "192.0.2.6")])
        self.assertEqual(DeviceConfig().get_manual_lights()["M"]["ip"], "192.0.2.6")
        self.window.remove_manual_light(self.window.keylight_widgets[0])
        self.assertEqual(self.shown(), [("M", "192.0.2.6")])

    async def test_offline_when_address_stops_answering_or_changes_owner(self):
        self.window._save_manual_light(LightInfo("192.0.2.5", 9123, "Desk", "M"))
        widget = self.window.keylight_widgets[0]
        mine = LightInfo("192.0.2.5", 9123, "Desk", "M")
        other = LightInfo("192.0.2.5", 9123, "Other", "X")
        for result, online in ((ProbeError(), False), (mine, True), (other, False)):
            async def probe(ip, port, result=result):
                if isinstance(result, Exception):
                    raise result
                return result

            self.window.service.probe = probe
            await self.window._poll_manual_light(widget)
            self.assertEqual(widget.online, online)
            self.assertEqual(widget.controls.isHidden(), not online)

    def test_manual_light_works_with_discovery_off(self):
        self.found("Auto", "192.0.2.1", "A")
        self.window._save_manual_light(LightInfo("192.0.2.5", 9123, "Desk", "M"))
        self.window.prefs.set("features.enable_discovery", False)
        self.window._apply_enable_discovery()
        self.assertEqual([w.isEnabled() for w in self.window.keylight_widgets], [False, True])


if __name__ == "__main__":
    unittest.main()
