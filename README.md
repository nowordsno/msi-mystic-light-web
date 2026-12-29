# MSI Mystic Light RGB Web Control Panel (800-series / `0DB0:0076`)

Web-based RGB lighting controller for MSI 800-series motherboards with the USB HID Mystic Light controller (`VID=0x0DB0`, `PID=0x0076`), adapted and tested on **MSI MPG B850 EDGE TI WIFI (MS-7E62)** on Linux.

Adapted from [stephenlzc/msi-mystic-light-web](https://github.com/stephenlzc/msi-mystic-light-web) using the 290-byte `0x50` HID protocol documented in OpenRGB's `MSIMotherboard761Controller`.

## Hardware & Protocol

- **Device:** USB HID `VID=0x0DB0`, `PID=0x0076` (`MSI MYSTIC LIGHT`)
- **Feature Report:** Report ID `0x50`, length **290 bytes** (`0x122`)
- **Layout:** `1` byte Report ID + `18` zone rows x `16` bytes + `1` commit byte at index `289` (`0x121`)
- **Zone rows (0-17):** `JARGB1`, `JARGB2`, `JARGB3`, `JAF`, `JPIPE1-5`, `JRGB1-2`, `ONBOARD1-6`, `SELECT_ALL`
- **Supported hardware modes:** `Static (0x02)`, `Breathing (0x04)`, `Color wave (0x01)`, `Fire (0x03)`, `Color ring (0x05)`, `Lightning (0x06)`, `Meteor (0x08)`, `Off (0x00)`

> **Note:** This fork targets the 290-byte `0x50` protocol used on MSI 800-series boards (`0DB0:0076`). For older 185-byte `0x52` boards (`1462:7D99`, e.g. B760M), use the upstream repository.

## Quick Start (One-off / Local)

With [uv](https://docs.astral.sh/uv/) (no system packages or virtualenv setup required):

```bash
uv run --with flask --with hidapi python3 server.py
```

Or with system Python packages:

```bash
pip install flask hidapi
python3 server.py
```

Open `http://127.0.0.1:17700` in your browser.

### USB Permissions

If opening the HID device fails with a permission error, either run with `sudo` or add a udev rule (e.g. `/etc/udev/rules.d/99-msi-mystic-light.rules`):

```udev
SUBSYSTEM=="usb", ATTRS{idVendor}=="0db0", ATTRS{idProduct}=="0076", MODE="0666"
KERNEL=="hidraw*", ATTRS{idVendor}=="0db0", ATTRS{idProduct}=="0076", MODE="0666"
```

Then reload udev:

```bash
sudo udevadm control --reload-rules && sudo udevadm trigger
```

## Features

- English Web UI (zone controls, color presets, master ON/OFF switch, optional time schedule)
- Master OFF sets hardware `mode = 0x00` across all 18 slots
- Brightness (`0-100%` mapped to hardware `0-5`) and speed (`Low` / `Med` / `High`) encoded in `opt2`
- REST API on port `17700`: `/api/status`, `/api/modes`, `/api/presets`, `/api/set`, `/api/set_zone`, `/api/master`, `/api/schedule`

## File Structure

```text
msi-mystic-light-web/
├── controller.py       # 290-byte 0x50 HID controller for 0DB0:0076
├── server.py           # Flask web server & REST API (port 17700)
├── scheduler.py        # Optional time-based auto-switching
├── presets.json        # English color presets
├── templates/index.html
└── static/
    ├── css/style.css
    └── js/app.js
```

## Acknowledgments

- [stephenlzc/msi-mystic-light-web](https://github.com/stephenlzc/msi-mystic-light-web) - original Flask web UI and project structure
- [OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB) (`MSIMotherboard761Controller`) - 290-byte `0x50` protocol reference for MSI 800-series boards

## License

MIT
