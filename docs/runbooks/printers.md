# Thermal printers and the print agent

The cloud queues kitchen tickets and bills. A small agent at the restaurant collects them and prints. It only makes outbound requests, so the restaurant network needs no open ports.

## Hardware

Any ESC/POS thermal printer with a network (port 9100) or USB connection. 80 mm paper for bills, 80 or 58 mm for kitchen tickets. Give each network printer a fixed IP.

## Steps

1. In the ops app, Setup, Menu structure, add stations (for example Tandoor, Curry, Bar) with the printer name for each. Then open Menu, edit each dish and pick its station.
2. In Settings, Devices, register a device of kind `printer_agent`. Copy the token now; it is shown once.
3. On a PC or Raspberry Pi at the restaurant, install the agent and set its environment. See [print-agent/README.md](../../print-agent/README.md). Map each station name to a printer, for example `RMS_PRINTERS=Tandoor=tcp://192.168.1.50:9100,Bar=tcp://192.168.1.51:9100`.
4. Run it as a service with the included systemd file.
5. Turn on the `printing` flag in Settings.
6. Place a test order. The ticket prints at the station's printer.

## When printing fails

The server retries a job three times, then marks it failed. Retry it from Settings, Print jobs, or reprint a ticket from the table's order screen. If an owner phone is set, the owner gets a WhatsApp alert. Common causes: printer off or out of paper, wrong IP, the agent PC asleep.

## Not verified on hardware

The agent is tested against a fake TCP printer. Check a real printer's character width and cut command before go-live.
