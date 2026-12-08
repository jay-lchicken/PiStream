# Security and Tailscale access

The packaged server runs as the dedicated `pistream` account with `NoNewPrivileges` and access to the audio, video and render groups. The independent media worker uses the same account. The service gets write access to its single state directory. The database and setup code are owner-only. Passwords use scrypt with a unique salt, while session tokens are random and stored as hashes. Login and bootstrap are rate-limited. Configuration backup and diagnostic export omit credentials.

Tailscale writes use a separate systemd-activated Unix socket available to the service account. The root helper accepts six narrowly validated operations, runs fixed argument lists and handles a single connection at a time. It reads optional enrollment credentials via the socket and an owner-only temporary file. Install requests are restricted to the official package repository for the detected distribution and do not automatically enroll the device.

The initial administrator needs the random pairing code from the operating system. Tailscale membership alone does not authenticate a dashboard administrator. The mDNS advertisement includes device name, role and release version. Local read-only discovery advertises and polls only announced PiStream devices on directly connected private IPv4 networks. Tailnet discovery checks only online peer IPv4 addresses listed by the local Tailscale daemon, on dashboard ports. It pins IP destinations, does not follow HTTP redirects, and caps concurrency and request size. Keep discovery on networks where device names and stream availability are appropriate to share.

## Network exposure

The native package listens for the dashboard on all IPv4 interfaces so that setup works from another device. Keep TCP 8080 on a trusted management LAN or limit access with a firewall. For tailnet-only dashboard access, set `PISTREAM_BIND=127.0.0.1` in `/etc/pistream/pistream.env`, restart PiStream and configure Tailscale Serve on each appliance after enrollment:

```sh
sudo tailscale serve --bg http://127.0.0.1:8080
```

A loopback-only dashboard disables direct HTTP peer discovery at TCP 8080. You can still enter the transmitter’s MagicDNS name manually. Configure HTTPS for a shared management LAN through a trusted local reverse proxy and preserve the Host header. The service trusts forwarded information only from loopback by default.

Permit TCP 8080 only between authorized viewers/administrators and the PiStream hosts if using HTTP peer discovery. Give receivers access to UDP 9000 on the transmitter (or the port you selected). If using Serve, allow the proxy’s HTTPS port for the administrators who need it. Use your tailnet's grants or ACLs. Do not expose the dashboard through public Funnel or forward its port from the Internet.

SRT supports optional passphrase encryption for private LAN use. Set the same passphrase on both ends. On Tailscale, network traffic is already encrypted. Tailnet access rules and LAN isolation are important because SRT listeners expose a media port separately from the dashboard. The database stores SRT passphrases in plaintext behind filesystem permissions so the service can restart unattended. Restrict access to the filesystem and protect device backups.

References: [Tailscale Linux installation](https://tailscale.com/docs/install/linux), [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve), [HTTPS certificates](https://tailscale.com/docs/how-to/set-up-https-certificates).
