"""Discover monitor indices in the current GTK desktop session."""
import json


def main():
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, Gtk

    ready, _ = Gtk.init_check()
    results = []
    if ready:
        display = Gdk.Display.get_default()
        for index in range(display.get_n_monitors()):
            monitor = display.get_monitor(index)
            geometry = monitor.get_geometry()
            results.append({"id": f"desktop:{index}", "name": monitor.get_model() or f"Monitor {index + 1}",
                            "type": "desktop", "monitor_index": index,
                            "modes": [f"{geometry.width}x{geometry.height}"]})
    print(json.dumps(results))


if __name__ == "__main__":
    main()
