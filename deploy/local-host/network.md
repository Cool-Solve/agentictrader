# Network Notes

- Keep the dashboard bound to `127.0.0.1`.
- Reach the dashboard through Tailscale, a VPN, or an SSH tunnel instead of opening a public port.
- Example SSH tunnel from a laptop:
  `ssh -L 8000:127.0.0.1:8000 user@mac-host`
- Confirm the Upstox-facing traffic uses the already-approved static public IP before turning on live canary mode.
