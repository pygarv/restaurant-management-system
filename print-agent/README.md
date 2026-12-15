# Print agent

A small program that runs on a PC or Raspberry Pi at the restaurant. It asks the server for
tickets and bills waiting to print and sends them to the thermal printers. It only makes
outbound requests, so the restaurant network needs no open ports.

## Set up

1. In the ops app, register a device of kind `printer_agent` (Settings, Devices) and copy its token. The token is shown once.
2. Install: `pip install .` (Python 3.12 or newer) or `uv sync`.
3. Set the environment (see `agent.env.example`) and run `rms-print-agent`.
4. To keep it running, copy `rms-print-agent.service` to `/etc/systemd/system/`, edit the paths,
   then `systemctl enable --now rms-print-agent`.

## Settings

| Variable | Meaning |
|---|---|
| `RMS_API_URL` | Server address, for example `https://tadka.example.com` |
| `RMS_DEVICE_TOKEN` | Token of the `printer_agent` device |
| `RMS_PRINTERS` | Comma list of `Name=target`. The name is the one given to the station in the ops app |
| `RMS_DEFAULT_PRINTER` | Printer for jobs with no name (bills). Optional when only one printer is listed |
| `RMS_POLL_SECONDS` | Wait between checks when idle. Default 2 |

Targets: `tcp://192.168.1.50:9100` (network printer), `usb:/dev/usb/lp0` (printer device file),
`file:/path` (append to a file), `console:` (discard; for trying the setup).

A job that cannot print is reported back. The server tries each job three times, then marks it
failed so staff can reprint it, and the owner gets a WhatsApp alert if an owner phone is set.

## Develop

```
uv sync
uv run ruff check . && uv run mypy src tests && uv run pytest
```
