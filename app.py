"""Local dashboard: the published pages plus a What if tab that reruns the risk engine. Usage: python app.py [port]"""
import json
import sys
import webbrowser
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

import risk
from report import build, cash_flows, render

HERE = Path(__file__).parent
PUBLIC = {"output", "docs", "index.html"}                 # never data/, which may hold real positions
RANGES = {"lapse": (0, .6), "rate_bp": (-300, 400), "baa_bp": (0, 800), "equity_fall": (0, .6), "usd_fall": (0, .3),
          "credit": (0, 3), "credit_line": (0, 3000)}


# Scenarios the sliders reproduce exactly. The others hit single asset classes, which one credit slider cannot.
PRESETS = {"Combined crisis": 1, "2008-style crisis": 1, "Credit recession": 1, "Liquidity stress": 0, "FX collateral": 0}


def presets(market):
    by_name = {s.name: s for s in risk.scenarios(market)}
    return {name: {k: getattr(by_name[name], k) for k in RANGES if k not in ("credit", "credit_line")} | {"credit": credit}
            for name, credit in PRESETS.items()}


def what_if(book, deal, request):
    """Capital and cash for every insurer under the requested shocks. Raises ValueError on bad input."""
    if not isinstance(request, dict) or set(request) != set(RANGES) | {"with_deal"}:
        raise ValueError(f"expected exactly: {', '.join([*RANGES, 'with_deal'])}")
    for name, (low, high) in RANGES.items():
        value = request[name]
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f"{name} must be a number from {low} to {high}")
    if type(request["with_deal"]) is not bool:
        raise ValueError("with_deal must be true or false")
    pos, liab, deriv, market = book
    shocks = {k: request[k] for k in RANGES if k != "credit_line"}
    if request["with_deal"]:
        pos = risk.add_deal(pos, deal)
    result = risk.evaluate(pos, liab.assign(credit_line=liab.get("credit_line", 0) + request["credit_line"]), deriv,
                           risk.custom_scenario(market, **shocks), market.set_index("series").latest["DGS10"])
    return cash_flows(result.assign(scenario="What if").set_index("scenario", append=True).swaplevel())["What if"]


def make_server(port, context=None):
    context = context or build()
    book, deal = risk.load()[:4], context["deal"]["fields"]
    page = render("dashboard.html.j2", context | {"live": True, "presets": presets(book[3])}).encode()

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args):
            super().__init__(*args, directory=HERE)

        def reply(self, status, body, kind):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            """Refuse other host names, so a website cannot reach this server through a DNS trick."""
            ok = self.headers.get("Host", "").rsplit(":", 1)[0] in ("localhost", "127.0.0.1")
            if not ok:
                self.send_error(403)
            return ok

        def do_GET(self):
            if not self.local():
                return
            path = self.path.split("?")[0]
            if path == "/":
                self.send_response(302)
                self.send_header("Location", "/output/dashboard.html")
                self.end_headers()
            elif path == "/output/dashboard.html":
                self.reply(200, page, "text/html; charset=utf-8")
            else:
                super().do_GET()

        def send_head(self):
            parts = Path(self.translate_path(self.path)).relative_to(HERE).parts
            if not parts or parts[0] not in PUBLIC:
                return self.send_error(404)
            return super().send_head()

        def do_POST(self):
            if not self.local():
                return
            if self.path != "/api/what-if":
                return self.send_error(404)
            try:
                body = self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 10_000))
                self.reply(200, json.dumps(what_if(book, deal, json.loads(body))).encode(), "application/json")
            except ValueError as error:                    # includes malformed JSON
                self.reply(400, json.dumps({"error": str(error)}).encode(), "application/json")

        def log_message(self, *args):
            pass

    return HTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    print("Running the model...")
    try:
        server = make_server(port)
    except OSError:
        sys.exit(f"Port {port} is in use. Try: python app.py {port + 1}")
    url = f"http://localhost:{port}"
    print(f"Dashboard: {url}  (Ctrl+C to stop; restart after changing files in data/)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
