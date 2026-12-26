import gc
import os
import sys
from pathlib import Path


def main() -> int:
    if sys.platform != "win32":
        print("The control probe looks at the windows of Windows. It does nothing on this system.", file=sys.stderr)
        return 1
    from probe.desktop import Desktop, dpi_aware
    from probe.reader import Reader
    from probe.window import App

    dpi_aware()
    home = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    app = App(Desktop(), Reader, Path(home, "ControlProbe", "reports"))
    app.run()
    del app
    gc.collect()  # here and not in the thread that asks Windows: Tk stops the program if another thread frees its window
    return 0


if __name__ == "__main__":
    sys.exit(main())
