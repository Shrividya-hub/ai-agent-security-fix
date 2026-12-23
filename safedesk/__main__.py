"""Start SafeDesk:  python -m safedesk   (optional: a port number, default 8765)"""

import sys
import webbrowser

from .server import make_server


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    server = make_server(port=port)
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"SafeDesk is running at {url}  (this computer only; press Ctrl+C to stop)")
    print("Sending is simulated: no real email is ever sent.")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


main()
