"""Pure Python contract checks that can run without Linux media dependencies."""
from contextlib import nullcontext
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from pistream.media import video_dimensions
from pistream.transport import SRT


class FakeElement:
    def __init__(self):
        self.properties = {}

    def set_property(self, name, value):
        self.properties[name] = value

    def find_property(self, name):
        return name == "auto-reconnect"


class FakeGst:
    @staticmethod
    def util_set_object_arg(element, name, value):
        element.set_property(name, value)


class NativeContracts(unittest.TestCase):
    def test_video_dimensions_accept_plain_and_wrapped_gstreamer_structures(self):
        class Structure:
            def get_int(self, field):
                return (True, 1920) if field == "width" else (False, 0)

        class Caps:
            def __init__(self, structure):
                self.structure = structure

            def get_size(self):
                return int(self.structure is not None)

            def get_structure(self, index):
                return self.structure

        structure = Structure()
        self.assertEqual(video_dimensions(Caps(structure)), (1920, None))
        self.assertEqual(video_dimensions(Caps(nullcontext(structure))), (1920, None))
        self.assertEqual(video_dimensions(Caps(None)), (None, None))
        self.assertEqual(video_dimensions(None), (None, None))

    def test_listener_uses_only_configured_address(self):
        element = FakeElement()
        SRT.configure(FakeGst, element, {"role": "server", "listen_ip": "192.168.10.4", "srt_port": 9000,
                                         "latency_ms": 120, "passphrase": "example-secret"})
        self.assertIn("mode=listener", element.properties["uri"])
        self.assertNotIn("example-secret", element.properties["uri"])
        self.assertEqual(element.properties["localaddress"], "192.168.10.4")
        self.assertEqual(element.properties["passphrase"], "example-secret")
        self.assertEqual(element.properties["pbkeylen"], "32")

    def test_caller_leaves_interface_to_host(self):
        element = FakeElement()
        SRT.configure(FakeGst, element, {"role": "client", "target_ip": "100.64.1.2", "remote_port": 9000,
                                         "latency_ms": 120})
        self.assertEqual(element.properties["uri"], "srt://100.64.1.2:9000?mode=caller&latency=120")
        self.assertIs(element.properties["auto-reconnect"], False)
        self.assertNotIn("localaddress", element.properties)

    def test_helper_rejects_invalid_operations_without_running_commands(self):
        spec = importlib.util.spec_from_file_location("helper", ROOT / "packaging/tailscale-helper.py")
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        for payload in (
            {"action": "install", "key": "tskey-auth-do-not-show", "hostname": ""},
            {"action": "hostname", "key": "", "hostname": "--invalid"},
            {"action": "unknown", "key": "", "hostname": ""},
        ):
            with self.subTest(action=payload["action"]), self.assertRaises(ValueError):
                helper.validate(payload)
        self.assertEqual(helper.validate({"action": "hostname", "key": "", "hostname": "living-room"}),
                         ("hostname", "", "living-room"))

    def test_shell_scripts_are_parseable(self):
        scripts = list((ROOT / "packaging").glob("*.sh")) + list((ROOT / "scripts").glob("*.sh"))
        scripts += [ROOT / "packaging/debian" / script for script in ("postinst", "prerm", "postrm")]
        for script in scripts:
            with self.subTest(script=script.name):
                self.assertEqual(subprocess.run(["sh", "-n", str(script)], check=False).returncode, 0)


if __name__ == "__main__":
    unittest.main()
