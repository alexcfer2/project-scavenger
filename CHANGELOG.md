# Changelog

Scavenger reads this file from GitHub when you ask it to check for updates, so keep the format: newest first, one
`## version - date` heading each, and plain one-line bullets.

## 0.13.1 - 2026-12-09

- Slow router links are easier to notice: every slow one is listed, which port to check, and whether it used to be faster
- "What we noticed" shows everything, not only the first five

## 0.13.0 - 2026-12-09

- Connect as many Proxmox servers as you have
- Differences use a device's current name

## 0.12.2 - 2026-12-09

- A device that moves to another network now moves on the map

## 0.12.1 - 2026-12-08

- Home Assistant shows your internet speed, from Scavenger's nightly test
- The nightly speed test now runs at night where you are

## 0.12.0 - 2026-12-08

- Home Assistant: differences from your design and alerts, on your dashboards and phone
- With ping tracking on, a missing device is noticed in about half an hour

## 0.11.3 - 2026-12-08

- A link to send feedback, under your account > Scavenger version

## 0.11.2 - 2026-12-08

- Install and update with one command, on a PC or a Raspberry Pi

## 0.11.0 - 2026-12-07

- Back up everything to one encrypted file, and restore it here or on a new machine
- A secure (HTTPS) address, so your password can't be read on your network
- Change your password, and sign out everywhere else
- Security: stronger limits on password guessing and oversized requests

## 0.10.1 - 2026-12-07

- Response times are always on the map while tracking
- Speed tests that come through the router ask which device they were on

## 0.10.0 - 2026-12-07

- Network health: see which devices respond slowly, drop out or stop answering, with graphs
- Test the speed of any phone or computer from its browser
- Test and track your internet speed

## 0.9.1 - 2026-12-07

- A new logo
- With the side panel hidden, the map fills the width of the screen

## 0.9.0 - 2026-12-07

- Connect WireGuard to see who has a key to your network, and which keys are no longer used
- A warning when a password manager or control panel is open to the internet
- Hide the side panel to give the map more room
- Hide a suggestion once you've checked it; it comes back if things change

## 0.8.0 - 2026-12-07

- Connect a Synology NAS to see its storage, disk health and network ports
- Connection speeds reported by the NAS appear on the map by themselves
- Clearer steps and messages when connecting Docker

## 0.7.0 - 2026-12-07

- Connect Docker to see the apps on each machine, and which app a public address leads to
- All connections are in one place

## 0.6.4 - 2026-12-07

- Wi-Fi has its own box, with a line from its access point: devices without a cable are assumed to be on it

## 0.6.3 - 2026-12-07

- The map shows switch ports and network ports, and each line ends at the right one

## 0.6.2 - 2026-12-07

- Switches: say how many ports, then choose what's in each one; the lines draw themselves

## 0.6.1 - 2026-12-07

- Switches you add appear on the map, with lines to everything plugged into them
- Connection speeds on those lines: your router's own, or the ones you set
- VMs and containers are shown inside the machine they run on
- Drop a device onto a switch to connect it

## 0.6.0 - 2026-12-07

- Design your network on a drawing board: add, drag, connect and remove
- Add things Scavenger can't see, like a simple switch, and networks you plan to create

## 0.5.1 - 2026-12-07

- Each Cloudflare Tunnel has its own box on the map
- A tunnel that runs on several machines can show all of them

## 0.5.0 - 2026-12-07

- Automatic map of your network, with findings in plain language
- Connect OPNsense and Proxmox to see every network, VM and container
- Connect Tailscale and Cloudflare to see who can reach you from outside
- Design how you want your network, and see when reality differs
- Name devices, and Scavenger recognises similar ones
- See which version you run and check for updates
