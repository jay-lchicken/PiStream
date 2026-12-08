"""Media transport configuration. The initial protocol is SRT over UDP."""


class SRT:
    @staticmethod
    def configure(gst, element, config):
        listener = config["role"] == "server"
        address, port = ((config["listen_ip"], config["srt_port"]) if listener else
                         (config["target_ip"], config["remote_port"]))
        mode = "listener" if listener else "caller"
        element.set_property("uri", f"srt://{address}:{port}?mode={mode}&latency={config['latency_ms']}")
        element.set_property("poll-timeout", 500)
        if listener:
            element.set_property("localaddress", address)
            element.set_property("localport", port)
        elif element.find_property("auto-reconnect"):
            element.set_property("auto-reconnect", False)
        if secret := config.get("passphrase"):
            element.set_property("passphrase", secret)
            gst.util_set_object_arg(element, "pbkeylen", "32")
