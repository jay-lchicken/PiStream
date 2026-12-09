import { useCallback, useEffect, useState } from "react"
import type { FormEvent, ReactNode } from "react"
import {
  Activity, ArrowDownToLine, ArrowLeft, ArrowRight, Cable, Check, ChevronRight, CircleAlert, Cpu, Globe2,
  HardDrive, LayoutDashboard, LogOut, Menu, Monitor, Network, Play, RadioTower, RefreshCw, Settings2,
  SlidersHorizontal, Square, Terminal, Wifi, X,
} from "lucide-react"
import { Button } from "./components/ui/button"
import { request } from "./api"
import type { Config, Device, Discovery, Hardware, Interface, Log, Preset, Session, Status, Tail } from "./api"
import { metric, stateLabels, uptime } from "./presentation"

const sections = [
  { name: "Overview", icon: LayoutDashboard, description: "Monitor this device and its active stream." },
  { name: "Streaming", icon: SlidersHorizontal, description: "Configure HDMI capture or playback over SRT." },
  { name: "Network", icon: Network, description: "Manage local interfaces and private Tailscale access." },
  { name: "Devices", icon: Monitor, description: "Find PiStream devices on your LAN and tailnet." },
  { name: "Diagnostics", icon: Activity, description: "Inspect media capabilities, system health, and recent events." },
  { name: "Settings", icon: Settings2, description: "Manage your appliance, administrator account, and configuration." },
] as const
type Page = typeof sections[number]["name"]
type Edit = <K extends keyof Config>(key: K, value: Config[K]) => void
type Run = (work: () => Promise<unknown>, message?: string) => Promise<void>
type Option = { label: string; value: string; disabled?: boolean }
const option = (value: string, label = value): Option => ({ value, label })
const choices = (items: { id: string; name: string }[]) => items.map(item => option(item.id, item.name))
const emptyDiscovery: Discovery = { devices: [], scanning: false }
const wizardSteps = ["Welcome", "Operating mode", "Hardware", "Network", "Source or server", "Quality", "Test", "Complete"]

function Brand() {
  return <div className="brand"><span className="brand-mark"><RadioTower size={21} /></span><span>PiStream</span></div>
}

function Card({ title, icon, children, className = "" }: { title?: string; icon?: ReactNode; children: ReactNode; className?: string }) {
  return <section className={`card ${className}`}>{title && <div className="card-title">{icon}{title}</div>}{children}</section>
}

function Badge({ tone = "", children }: { tone?: string; children: ReactNode }) {
  return <span className={`badge ${tone}`}><i />{children}</span>
}

function Field({ label, children, help }: { label: string; children: ReactNode; help?: string }) {
  return <label className="field"><span>{label}</span>{children}{help && <small>{help}</small>}</label>
}

function Select({ label, value, options, onChange }: { label: string; value: string; options: Option[]; onChange: (value: string) => void }) {
  const entries = options.some(item => item.value === value) || !value ? options : [...options, option(value, `${value} (unavailable)`)]
  return <Field label={label}><select value={value} onChange={event => onChange(event.target.value)}>
    {entries.map(item => <option key={item.value} value={item.value} disabled={item.disabled}>{item.label}</option>)}
  </select></Field>
}

function NumberField({ label, value, min, max, onChange }: {
  label: string; value: number; min: number; max: number; onChange: (value: number) => void;
}) {
  return <Field label={label}><input type="number" min={min} max={max} value={value}
    onChange={event => onChange(Number(event.target.value))} /></Field>
}

function Toggle({ label, value, onChange }: { label: string; value: boolean; onChange: (value: boolean) => void }) {
  return <label className="toggle"><input type="checkbox" checked={value} onChange={event => onChange(event.target.checked)} />{label}</label>
}

function Rows({ children }: { children: ReactNode }) { return <dl className="rows">{children}</dl> }
function Row({ label, children }: { label: string; children: ReactNode }) {
  return <div><dt>{label}</dt><dd>{children || "Unavailable"}</dd></div>
}

function Logs({ entries }: { entries: Log[] }) {
  return entries.length ? <div className="logs">{[...entries].reverse().map((entry, index) =>
    <div className="log" key={`${entry.time}-${index}`}><span className={entry.level}>{entry.level}</span>
      <span>{entry.message}</span><time dateTime={entry.time}>{new Date(entry.time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</time>
    </div>)}</div> : <p className="empty">No events to display.</p>
}

function Auth({ session, onDone }: { session: Session; onDone: () => Promise<void> }) {
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true); setError("")
    const form = new FormData(event.currentTarget)
    try {
      await request(session.needs_admin ? "/session/bootstrap" : "/session/login", "POST", Object.fromEntries(form))
      await onDone()
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return <div className="entry"><div className="entry-inner"><Brand /><Card>
    <h1>{session.needs_admin ? "Set up PiStream" : "Sign in"}</h1>
    <p>{session.needs_admin ? "Create the administrator account for this device." : "Sign in to manage this device."}</p>
    <form onSubmit={submit} className="form-stack">
      {session.needs_admin && <>
        <Field label="Device name"><input name="name" defaultValue="PiStream" required maxLength={48} /></Field>
        <Field label="Device setup code" help="On the PiStream device, run sudo cat /var/lib/pistream/setup-code.">
          <input name="code" required autoComplete="off" autoCapitalize="off" spellCheck={false} />
        </Field>
      </>}
      <Field label="Username"><input name="username" required maxLength={40} autoComplete="username" /></Field>
      <Field label="Password" help={session.needs_admin ? "Use at least 12 characters." : undefined}>
        <input name="password" type="password" required maxLength={128} minLength={session.needs_admin ? 12 : 1}
          autoComplete={session.needs_admin ? "new-password" : "current-password"} />
      </Field>
      {error && <div className="notice danger" role="alert">{error}</div>}
      <Button disabled={busy} type="submit">{busy ? "Please wait…" : session.needs_admin ? "Create administrator" : "Sign in"}<ArrowRight size={16} /></Button>
    </form>
  </Card></div></div>
}

function VideoPreview({ role, stream }: { role: Config["role"]; stream?: Status["stream"] }) {
  const streaming = stream?.state === "STREAMING" && stream.role === role
  const transmitter = role === "server"
  const [jpeg, setJpeg] = useState<string | null>(null)

  useEffect(() => {
    if (!streaming) {
      setJpeg(null)
      return
    }
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined

    async function refresh() {
      try {
        if (!document.hidden) {
          const frame = await request<{ jpeg: string | null }>("/stream/preview", "GET", undefined, controller.signal)
          if (!controller.signal.aborted) setJpeg(frame.jpeg)
        }
      } catch {
        if (!controller.signal.aborted) setJpeg(null)
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, 250)
      }
    }

    void refresh()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [streaming])

  return <Card title={transmitter ? "Input preview" : "Received video"} icon={<Monitor size={17} />}>
    <div className="video-preview">
      {streaming && jpeg ? <img src={`data:image/jpeg;base64,${jpeg}`} alt={transmitter ? "Live transmitter input" : "Live video received by PiStream"} /> :
        <p role="status">{streaming ? "Waiting for preview frames…" :
          transmitter ? "Start the transmitter to preview its video input." : "The preview appears when the receiver gets video."}</p>}
    </div>
  </Card>
}

function Overview({ config, status, go, action, disabled }: {
  config: Config; status: Status | null; go: (page: Page) => void; action: () => void; disabled: boolean;
}) {
  const state = status?.stream.state ?? "IDLE"
  const active = state === "STREAMING"
  const running = !["IDLE", "ERROR"].includes(state)
  const stats = status?.stats
  const system = status?.metrics
  const tiles = [
    { icon: Monitor, label: "Resolution", value: stats?.width && stats.height ? `${stats.width} × ${stats.height}` : "Unavailable" },
    { icon: Activity, label: "Frame rate", value: metric(stats?.fps, " fps") },
    { icon: Wifi, label: "Video bitrate", value: metric(stats?.video_kbps, " kbps") },
    { icon: Cable, label: config.role === "server" ? "Connected receivers" : "Decoded frames",
      value: metric(config.role === "server" ? stats?.clients : stats?.video_frames, "") },
  ]
  return <div className="page-stack">
    <div className="overview-grid"><Card className="stream-hero">
      <div className="hero-top"><span className="hero-icon"><RadioTower size={24} /></span>
        <Badge tone={active ? "good" : state === "ERROR" ? "bad" : running ? "pending" : ""}>{stateLabels[state] ?? state}</Badge></div>
      <h2>{config.role === "server" ? "HDMI transmitter" : "HDMI receiver"}</h2>
      <p>{config.role === "server" ? (config.source === "test" ? "Synthetic video and audio source" : "Capture video and audio from an HDMI input") :
        config.remote_host ? `Server ${config.remote_host}:${config.remote_port}` : "Select a PiStream server to receive video and audio"}</p>
      {status?.stream.error && <div className="notice danger" role="alert">{status.stream.error}</div>}
      <div className="actions"><Button onClick={action} disabled={disabled}>
        {running ? <Square size={15} /> : <Play size={16} />}{running ? (config.role === "server" ? "Stop stream" : "Disconnect") : (config.role === "server" ? "Start stream" : "Connect")}</Button>
        <Button variant="outline" onClick={() => go("Streaming")}>Configure<ChevronRight size={15} /></Button></div>
    </Card>
    <Card title="System health" icon={<Cpu size={17} />}>
      <div className="utilization">
        {[["CPU usage", system?.cpu_percent], ["Memory", system?.memory_percent]].map(([label, value]) =>
          <div key={label}><div className="usage-label"><span>{label}</span><strong>{metric(value as number | undefined, "%")}</strong></div>
            <progress max={100} value={typeof value === "number" ? value : 0} aria-label={String(label)} /></div>)}
      </div>
      <Rows><Row label="CPU temperature">{metric(system?.temperature_c, " °C")}</Row><Row label="System uptime">{uptime(system?.uptime_seconds)}</Row></Rows>
    </Card></div>
    <VideoPreview role={config.role} stream={status?.stream} />
    <div className="stat-grid">{tiles.map(({ icon: Icon, label, value }) => <Card className="stat" key={label}><Icon size={17} />
      <span>{label}</span><strong className={value === "Unavailable" ? "unavailable" : ""}>{value}</strong></Card>)}</div>
    <div className="overview-grid lower"><Card title="Stream details" icon={<Cable size={17} />}>
      <Rows><Row label="Transport">SRT · MPEG-TS</Row><Row label={config.role === "server" ? "Active encoder" : "Active decoder"}>{status?.stream.codec}</Row>
        <Row label="Network throughput">{metric(system?.throughput_kbps, " kbps")}</Row>
        <Row label="Tailscale">{status?.tailscale === "Running" ? "Connected" : status?.tailscale}</Row></Rows>
    </Card><Card title="Recent warnings" icon={<CircleAlert size={17} />}><Logs entries={status?.warnings ?? []} /></Card></div>
  </div>
}

function Role({ config, edit }: { config: Config; edit: Edit }) {
  return <div className="role-grid">{(["server", "client"] as const).map(role => {
    const Icon = role === "server" ? RadioTower : Monitor
    return <button type="button" className={`role-option ${config.role === role ? "selected" : ""}`} key={role}
      aria-pressed={config.role === role} onClick={() => edit("role", role)}>
      <Icon size={20} /><span><strong>{role === "server" ? "Transmitter" : "Receiver"}</strong>
        <small>{role === "server" ? "Send video from HDMI" : "Play video on a display"}</small></span>{config.role === role && <Check size={17} />}</button>
  })}</div>
}

function Source({ config, edit, hw, discovery, demo }: {
  config: Config; edit: Edit; hw: Hardware | null; discovery: Discovery; demo: boolean;
}) {
  if (config.role === "server") {
    return <div className="form-grid">
      <Select label="Video source" value={config.source} options={[option("capture", "HDMI capture"), option("test", "Synthetic test pattern")]}
        onChange={value => { edit("source", value as Config["source"]); if (value === "test" && config.encoder === "passthrough") edit("encoder", "auto") }} />
      {config.source === "capture" && <>
        <Select label="Video input" value={config.video_device} options={[option("", "Automatic"), ...choices(hw?.inputs.video ?? [])]} onChange={value => edit("video_device", value)} />
        <Select label="Capture format" value={config.capture_format} options={[option("auto", "Automatic"), option("mjpeg", "MJPEG"), option("h264", "H.264 passthrough"), ...["YUY2", "NV12", "UYVY", "I420"].map(value => option(value))]}
          onChange={value => edit("capture_format", value)} />
        {config.audio_enabled && <Select label="Audio input" value={config.audio_input}
          options={[option("auto", "Match HDMI capture"), option("default", "ALSA default"), ...choices(hw?.inputs.audio ?? [])]} onChange={value => edit("audio_input", value)} />}
      </>}
      <Toggle label={config.source === "test" ? "Play synthetic audio tone" : "Capture audio"} value={config.audio_enabled} onChange={value => edit("audio_enabled", value)} />
    </div>
  }
  return <div className="form-grid">
    <Select label="Discovered server" value={discovery.devices.find(device => device.address === config.remote_host && device.stream_port === config.remote_port)?.id ?? ""}
      options={[option("", "Manual address"), ...discovery.devices.filter(device => device.role === "server").map(device =>
        ({ value: device.id, label: `${device.name} · ${device.network}`, disabled: !device.available }))]}
      onChange={value => { const device = discovery.devices.find(item => item.id === value); if (device?.stream_port) { edit("remote_host", device.address); edit("remote_port", device.stream_port) } }} />
    <Field label="Server address" help="LAN IP, Tailscale IP, or MagicDNS hostname"><input value={config.remote_host} onChange={event => edit("remote_host", event.target.value)} placeholder="192.168.1.10" /></Field>
    <Select label="Renderer" value={config.render} options={[option("auto", "Automatic"), option("kms", "HDMI display (DRM/KMS)"),
      option("desktop", "Desktop (Wayland or X11)"), option("browser", "Browser preview (video only)"),
      ...(demo ? [option("fake", "Test output (no display)")] : [])]}
      onChange={value => { edit("render", value); edit("display", "auto") }} />
    {config.render === "browser" ? <p className="muted">Watch the incoming picture under Received video on Overview.</p> : <>
      <Select label="Display" value={config.display} options={[option("auto", "Automatic"), ...choices((hw?.outputs.displays ?? []).filter(item => config.render === "auto" || config.render === item.type))]}
        onChange={value => edit("display", value)} />
      <Select label="Audio output" value={config.audio_output} options={[option("default", "ALSA default"), ...choices(hw?.outputs.audio ?? [])]}
        onChange={value => edit("audio_output", value)} />
      <Select label="Idle screen" value={config.idle_screen} options={[option("black", "Black"), option("pattern", "Test pattern"), option("off", "Off")]}
        onChange={value => edit("idle_screen", value)} />
      <Toggle label="Play audio" value={config.audio_enabled} onChange={value => edit("audio_enabled", value)} />
      <Toggle label="Mute" value={config.muted} onChange={value => edit("muted", value)} />
      <Field label={`Volume ${config.volume}%`}><input type="range" min={0} max={150} value={config.volume} onChange={event => edit("volume", Number(event.target.value))} /></Field>
    </>}
  </div>
}

function Quality({ config, edit, hw }: { config: Config; edit: Edit; hw: Hardware | null }) {
  const device = hw?.inputs.video.find(item => item.id === config.video_device) ?? (!config.video_device ? hw?.inputs.video[0] : undefined)
  const current = config.encoder === "passthrough" ? "h264" : config.capture_format
  const presets = (hw?.inputs.presets ?? []).map(preset => ({ ...preset, supported: config.source === "test" || !!device &&
    (!device.modes.length || device.modes.some(mode => mode.width === preset.width && mode.height === preset.height &&
      mode.fps === preset.fps && (current === "auto" || current === mode.format))) }))
  const selected = presets.find(preset => preset.width === config.width && preset.height === config.height && preset.fps === config.fps && preset.video_kbps === config.video_kbps)?.name
  const handlers = {
    width: ["Width (px)", 160, 3840], height: ["Height (px)", 120, 2160], fps: ["Frame rate (fps)", 1, 120],
    video_kbps: ["Video bitrate (kbps)", 250, 50000], audio_kbps: ["Audio bitrate (kbps)", 32, 256],
  } as const
  function apply(preset: Preset) {
    edit("width", preset.width); edit("height", preset.height); edit("fps", preset.fps); edit("video_kbps", preset.video_kbps)
  }
  return <div className="form-grid">
    {config.role === "server" ? <>
      <Select label="Quality preset" value={selected ?? "custom"} options={[option("custom", "Custom"), ...presets.map(preset => ({
        label: `${preset.name} · ${preset.width}×${preset.height} / ${preset.fps}`, value: preset.name, disabled: !preset.supported }))]}
        onChange={value => { const preset = presets.find(item => item.name === value); if (preset) apply(preset) }} />
      <Select label="H.264 encoder" value={config.encoder} options={[option("auto", "Automatic"),
        ...(config.source === "capture" ? [option("passthrough", "Capture passthrough")] : []), ...(hw?.caps.encoders ?? []).map(value => option(value))]}
        onChange={value => edit("encoder", value)} />
      {(Object.keys(handlers) as (keyof typeof handlers)[]).map(key => <NumberField key={key} label={handlers[key][0]} min={handlers[key][1]}
        max={handlers[key][2]} value={config[key]} onChange={value => edit(key, value)} />)}
    </> : <Select label="H.264 decoder" value={config.decoder} options={[option("auto", "Automatic"), ...(hw?.caps.decoders ?? []).map(value => option(value))]}
      onChange={value => edit("decoder", value)} />}
  </div>
}

function Transport({ config, edit, hw }: { config: Config; edit: Edit; hw: Hardware | null }) {
  const port = config.role === "server" ? "srt_port" : "remote_port"
  return <div className="form-grid">
    <Field label="Protocol"><input value="SRT" readOnly /></Field>
    <NumberField label="UDP port" value={config[port]} min={1024} max={65535} onChange={value => edit(port, value)} />
    <NumberField label="SRT latency (ms)" value={config.latency_ms} min={20} max={8000} onChange={value => edit("latency_ms", value)} />
    {config.role === "server" && <Select label="Listen on" value={config.network}
      options={[option("auto", "Automatic (Tailscale, then LAN)"), ...(hw?.interfaces ?? []).map(item => option(item.address, `${item.name} · ${item.address}`))]}
      onChange={value => edit("network", value)} />}
    <Field label="SRT encryption passphrase" help={config.has_passphrase ? "A passphrase is saved. Use the same value on both devices." : "Optional. Use the same value on both devices."}>
      <input type="password" value={config.passphrase ?? ""} autoComplete="new-password" maxLength={79} placeholder={config.has_passphrase ? "Saved" : "10–79 characters"}
        onChange={event => edit("passphrase", event.target.value)} />
    </Field>
    {config.has_passphrase && <Button variant="outline" onClick={() => edit("passphrase", "")}>{config.passphrase === "" ? "Passphrase marked for removal" : "Remove saved passphrase"}</Button>}
  </div>
}

function NetworkPanel({ tail, interfaces, run, refresh, busy }: {
  tail: Tail | null; interfaces: Interface[]; run: Run; refresh: () => Promise<void>; busy: boolean;
}) {
  const [key, setKey] = useState("")
  const [hostname, setHostname] = useState("")
  const [diagnosis, setDiagnosis] = useState("")
  const [confirm, setConfirm] = useState<string | null>(null)
  const working = tail?.job.state === "running" || tail?.job.state === "authentication"
  function manage(action: string) {
    if (confirm !== action) { setConfirm(action); return }
    setConfirm(null)
    void run(async () => {
      await request(`/tailscale/${action}`, "POST", { confirm: true, key: action === "login" ? key : "", hostname: action === "hostname" ? hostname : "" })
      if (action === "login") setKey("")
      await refresh()
    })
  }
  function test(peer?: string) {
    void run(async () => {
      const data = await request<{ ok: boolean; output: string }>(`/tailscale/diagnostics${peer ? `?peer=${encodeURIComponent(peer)}` : ""}`)
      setDiagnosis(data.output || (data.ok ? "Check completed." : "No response."))
    })
  }
  return <div className="page-stack">
    <div className="two-grid"><Card title="Tailscale" icon={<Network size={17} />}>
      <Rows><Row label="Status"><Badge tone={tail?.state === "Running" ? "good" : ""}>{tail?.state ?? "Checking"}</Badge></Row>
        <Row label="Tailscale IPv4">{tail?.ip}</Row><Row label="MagicDNS">{tail?.hostname}</Row><Row label="Tailnet">{tail?.tailnet}</Row></Rows>
      <div className="actions">
        {!tail?.installed ? <Button disabled={busy || working || !tail} onClick={() => manage("install")}>Install Tailscale</Button> : <>
          {!tail.service_running && <Button disabled={busy || working} onClick={() => manage("start")}>Start service</Button>}
          <Button disabled={busy || working} onClick={() => manage("login")}>{tail.state === "Stopped" ? "Reconnect" : "Authenticate"}</Button>
          {tail.state === "Running" && <Button variant="outline" disabled={busy || working} onClick={() => manage("disconnect")}>Disconnect</Button>}
          <Button variant="outline" disabled={busy || working} onClick={() => manage("logout")}>Log out</Button>
          <Button variant="outline" disabled={busy} onClick={() => test()}>Run netcheck</Button>
        </>}
      </div>
      {tail?.installed && <div className="form-stack compact">
        <Field label="Enrollment key (optional)"><input type="password" autoComplete="off" value={key} onChange={event => setKey(event.target.value)} /></Field>
        <div className="inline-fields"><Field label="New Tailscale hostname"><input value={hostname} onChange={event => setHostname(event.target.value)} /></Field>
          <Button variant="outline" disabled={!hostname || working || busy} onClick={() => manage("hostname")}>Rename</Button></div>
      </div>}
      {confirm && <div className="notice" role="status"><span>Approve Tailscale {confirm} on this device.</span><div className="actions">
        <Button onClick={() => manage(confirm)}>Confirm {confirm}</Button><Button variant="outline" onClick={() => setConfirm(null)}>Cancel</Button></div></div>}
      {tail?.job.message && <div className={`notice ${tail.job.state === "error" ? "danger" : ""}`} role="status">{tail.job.message}</div>}
      {tail?.job.auth_url && <a className="text-link" href={tail.job.auth_url} target="_blank" rel="noreferrer">Open Tailscale sign-in <ArrowRight size={15} /></a>}
    </Card><Card title="Network interfaces" icon={<Globe2 size={17} />}>
      <Rows>{interfaces.map(item => <Row key={item.address} label={`${item.name} · ${item.scope}`}>{item.address}</Row>)}</Rows>
      {!interfaces.length && <p className="empty">No IPv4 interfaces detected.</p>}
    </Card></div>
    {diagnosis && <Card title="Connectivity test"><pre>{diagnosis}</pre></Card>}
    <Card title="Tailscale peers" icon={<RadioTower size={17} />}>
      {tail?.peers.length ? <div className="table-wrap"><table><thead><tr><th>Peer</th><th>IPv4 address</th><th>Route</th><th>Status</th><th>Test</th></tr></thead>
        <tbody>{tail.peers.map(peer => <tr key={peer.address}><td>{peer.name}</td><td>{peer.address}</td><td>{peer.connection ?? "Unavailable"}</td>
          <td><Badge tone={peer.online ? "good" : ""}>{peer.online ? "Online" : "Offline"}</Badge></td>
          <td><Button variant="outline" disabled={!peer.online || busy} onClick={() => test(peer.address)}>Ping</Button></td></tr>)}</tbody></table></div>
        : <p className="empty">No peers available.</p>}
    </Card>
  </div>
}

function Devices({ config, edit, discovery, onConnect, onRefresh, busy }: {
  config: Config; edit: Edit; discovery: Discovery; onConnect: (device?: Device) => void;
  onRefresh: () => void; busy: boolean;
}) {
  return <div className="page-stack">
    <Card title="Discovered devices" icon={<Monitor size={17} />}>
      <div className="actions card-toolbar"><Button variant="outline" onClick={onRefresh} disabled={busy || discovery.scanning}>
        <RefreshCw size={15} />{discovery.scanning ? "Searching…" : "Refresh discovery"}</Button></div>
      {discovery.devices.length ? <div className="table-wrap"><table><thead><tr>
        <th>Device</th><th>Network</th><th>Role</th><th>Status</th><th>Stream</th><th>Action</th>
      </tr></thead><tbody>{discovery.devices.map(device => <tr key={device.id}>
        <td><strong>{device.name}</strong><small>{device.address}{device.stream_port ? `:${device.stream_port}` : ""}</small></td>
        <td>{device.network}</td><td>{device.role === "server" ? "Transmitter" : "Receiver"}</td>
        <td><Badge tone={device.online ? "good" : ""}>{device.online ? "Online" : "Offline"}</Badge></td>
        <td>{device.available ? "Available" : "Unavailable"}</td>
        <td><Button variant="outline" disabled={!device.available || busy || config.role !== "client"} onClick={() => onConnect(device)}>Connect</Button></td>
      </tr>)}</tbody></table></div> : <p className="empty">{discovery.scanning ? "Looking for PiStream devices…" : "No PiStream devices found. Try a manual server address."}</p>}
    </Card>
    {config.role === "client" && <Card title="Manual connection">
      <div className="form-grid">
        <Field label="Server address"><input value={config.remote_host} onChange={event => edit("remote_host", event.target.value)} placeholder="192.168.1.10" /></Field>
        <NumberField label="UDP port" value={config.remote_port} min={1024} max={65535} onChange={value => edit("remote_port", value)} />
      </div><div className="actions"><Button disabled={busy || !config.remote_host} onClick={() => onConnect()}><Play size={16} />Connect</Button></div>
    </Card>}
  </div>
}

function download(filename: string, data: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }))
  const anchor = Object.assign(document.createElement("a"), { href: url, download: filename })
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function Diagnostics({ hw, status, logs, run, refresh }: {
  hw: Hardware | null; status: Status | null; logs: Log[]; run: Run; refresh: () => Promise<void>;
}) {
  return <div className="page-stack">
    <div className="actions"><Button variant="outline" onClick={() => void run(refresh)}><RefreshCw size={15} />Refresh hardware</Button>
      <Button variant="outline" onClick={() => void run(async () => download("pistream-diagnostics.json", await request("/diagnostics")))}><ArrowDownToLine size={16} />Export diagnostics</Button></div>
    <div className="two-grid"><Card title="Media capabilities" icon={<Cpu size={17} />}>
      {hw?.caps.error && <div className="notice danger">{hw.caps.error}</div>}
      <Rows><Row label="GStreamer">{hw?.caps.version}</Row><Row label="Encoder plugins">{hw?.caps.encoders.join(", ")}</Row>
        <Row label="Decoder plugins">{hw?.caps.decoders.join(", ")}</Row><Row label="Capture devices">{hw?.inputs.video.map(item => item.name).join(", ")}</Row>
        <Row label="Audio input devices">{hw?.inputs.audio.map(item => item.name).join(", ")}</Row><Row label="Displays">{hw?.outputs.displays.map(item => item.name).join(", ")}</Row></Rows>
    </Card><Card title="Transport statistics" icon={<Activity size={17} />}>
      <Rows><Row label="Video frames">{metric(status?.stats.video_frames, "")}</Row><Row label="Audio buffers">{metric(status?.stats.audio_buffers, "")}</Row>
        <Row label="Latest video–audio timestamp gap">{metric(status?.stats.av_pts_delta_ms, " ms")}</Row>
        {Object.entries(status?.stats.transport ?? {}).map(([name, value]) => <Row key={name} label={name}>{String(value)}</Row>)}</Rows>
    </Card></div>
    <Card title="Live log" icon={<Terminal size={17} />}><Logs entries={logs} /></Card>
  </div>
}

function Settings({ config, edit, run, save, busy, afterReset, afterRestore, activePort }: {
  config: Config; edit: Edit; run: Run; save: () => Promise<void>; busy: boolean; afterReset: () => Promise<void>;
  afterRestore: () => Promise<void>; activePort?: number;
}) {
  const [confirm, setConfirm] = useState("")
  async function changePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const values = Object.fromEntries(new FormData(form))
    await run(async () => { await request("/session/password", "POST", values); form.reset() }, "Password changed.")
  }
  return <div className="page-stack">
    <Card title="Device settings" icon={<Settings2 size={17} />}>
      <div className="form-grid">
        <Field label="Device name"><input value={config.name} onChange={event => edit("name", event.target.value)} maxLength={48} /></Field>
        <NumberField label="Dashboard port (applies after service restart)" value={config.dashboard_port} min={1024} max={65535} onChange={value => edit("dashboard_port", value)} />
        <Select label="Theme" value={config.theme} options={[option("system", "System"), option("light", "Light"), option("dark", "Dark")]}
          onChange={value => edit("theme", value as Config["theme"])} />
        <NumberField label="Initial retry interval (seconds)" value={config.retry_seconds} min={1} max={30} onChange={value => edit("retry_seconds", value)} />
        <Toggle label="Resume streaming at startup" value={config.resume} onChange={value => edit("resume", value)} />
        <Toggle label="Automatically recover streams" value={config.reconnect} onChange={value => edit("reconnect", value)} />
      </div>{activePort && activePort !== config.dashboard_port && <p className="muted">The dashboard is currently using port {activePort}.</p>}
      <div className="actions"><Button disabled={busy} onClick={() => void run(save, "Settings saved.")}>Save settings</Button></div>
    </Card>
    <Card title="Administrator password">
      <form onSubmit={changePassword}><div className="form-grid">
        <Field label="Current password"><input name="current" type="password" required autoComplete="current-password" /></Field>
        <Field label="New password"><input name="password" type="password" required minLength={12} autoComplete="new-password" /></Field>
      </div><div className="actions"><Button variant="outline" disabled={busy} type="submit">Change password</Button></div></form>
    </Card>
    <Card title="Backup and restore">
      <div className="actions"><Button variant="outline" onClick={() => void run(async () => download("pistream-settings.json", await request("/config/backup")))}>
        <ArrowDownToLine size={16} />Export settings</Button>
        <Field label="Restore a backup"><input type="file" accept=".json,application/json" disabled={busy} onChange={event => {
          const file = event.target.files?.[0]
          event.target.value = ""
          if (file) void run(async () => {
            if (file.size > 32768) throw new Error("Select a PiStream backup smaller than 32 KiB.")
            await request("/config/restore", "POST", JSON.parse(await file.text()))
            await afterRestore()
          }, "Configuration restored.")
        }} /></Field></div>
    </Card>
    <Card title="Factory reset">
      <p>Reset PiStream settings and remove the administrator account and sessions. Type RESET to confirm.</p>
      <div className="inline-fields reset"><Field label="Confirmation"><input value={confirm} onChange={event => setConfirm(event.target.value)} /></Field>
      <Button variant="danger" disabled={confirm !== "RESET" || busy} onClick={() => void run(async () => {
        await request("/config/reset", "POST", { confirm }); await afterReset()
      })}>Reset PiStream</Button></div>
    </Card>
  </div>
}

function Wizard({ config, edit, status, hardware, discovery, tail, run, busy, refreshTail, refreshHardware, scan, advance, action }: {
  config: Config; edit: Edit; status: Status | null; hardware: Hardware | null; discovery: Discovery; tail: Tail | null;
  run: Run; busy: boolean; refreshTail: () => Promise<void>; refreshHardware: () => Promise<void>; scan: () => void;
  advance: (step: number, done?: boolean) => void; action: () => void;
}) {
  const index = Math.max(0, Math.min(7, config.setup_step - 1))
  const titles = ["Name this device", "Choose an operating mode", "Check your hardware", "Set up your network",
    config.role === "server" ? "Choose the HDMI source" : "Choose a server", "Set stream quality", "Test your configuration", "Finish setup"]
  return <div className="wizard"><header><Brand /><span>Device setup</span></header>
    <main className="wizard-layout">
      <aside><ol className="wizard-steps">{wizardSteps.map((step, position) => <li key={step}
        aria-current={index === position ? "step" : undefined} className={position === index ? "current" : ""}>
        <i>{position < index ? <Check size={13} /> : position + 1}</i>{step}</li>)}</ol></aside>
      <div className="page-stack"><div><h1>{titles[index]}</h1></div>
      <Card>
        {index === 0 && <><p>Give this device a name so it’s easy to find on your network.</p>
          <Field label="Device name"><input maxLength={48} value={config.name} onChange={event => edit("name", event.target.value)} /></Field></>}
        {index === 1 && <Role config={config} edit={edit} />}
        {index === 2 && <><Rows>
          <Row label="Video inputs">{hardware?.inputs.video.map(device => device.name).join(", ")}</Row>
          <Row label="Audio inputs">{hardware?.inputs.audio.map(device => device.name).join(", ")}</Row>
          <Row label="Displays">{hardware?.outputs.displays.map(device => device.name).join(", ")}</Row>
          <Row label="Audio outputs">{hardware?.outputs.audio.map(device => device.name).join(", ")}</Row>
          <Row label="Media engine">{hardware?.caps.version ?? hardware?.caps.error}</Row></Rows>
          <div className="actions"><Button variant="outline" onClick={() => void run(refreshHardware)}><RefreshCw size={15} />Rescan hardware</Button></div></>}
        {index === 3 && <p>Use the local network, or set up Tailscale to connect across networks. You can configure Tailscale later.</p>}
        {index === 4 && <><Source config={config} edit={edit} hw={hardware} discovery={discovery} demo={Boolean(status?.demo)} />
          {config.role === "client" && <div className="actions"><Button variant="outline" onClick={scan}><RefreshCw size={15} />{discovery.scanning ? "Searching…" : "Find servers"}</Button></div>}</>}
        {index === 5 && <><Quality config={config} edit={edit} hw={hardware} /><Transport config={config} edit={edit} hw={hardware} /></>}
        {index === 6 && <><p>{config.role === "server" ? "Start a stream and check its status." : "Connect to the selected server and check the received video."}</p>
          <Rows><Row label="Media status">{status ? stateLabels[status.stream.state] : "Checking"}</Row><Row label="Codec">{status?.stream.codec}</Row></Rows>
          {status?.stream.error && <p className="notice danger">{status.stream.error}</p>}
          <div className="actions"><Button onClick={action} disabled={busy}>{status && !["IDLE", "ERROR"].includes(status.stream.state) ? "Stop test" : "Run test"}</Button></div></>}
        {index === 7 && <p>{config.name} is configured as an HDMI {config.role === "server" ? "transmitter" : "receiver"}. You can change these settings from the dashboard.</p>}
      </Card>
      {index === 3 && <NetworkPanel tail={tail} interfaces={hardware?.interfaces ?? []} run={run} refresh={refreshTail} busy={busy} />}
      {index === 6 && <VideoPreview role={config.role} stream={status?.stream} />}
      <div className="wizard-actions"><Button variant="outline" disabled={!index || busy} onClick={() => advance(index)}><ArrowLeft size={16} />Back</Button>
        <Button disabled={busy} onClick={() => advance(index + 2, index === 7)}>{index === 7 ? "Open dashboard" : "Continue"}<ArrowRight size={16} /></Button></div>
      </div>
    </main>
  </div>
}

export default function App() {
  const [session, setSession] = useState<Session | null>(null)
  const [config, setConfig] = useState<Config | null>(null)
  const [status, setStatus] = useState<Status | null>(null)
  const [hw, setHw] = useState<Hardware | null>(null)
  const [tail, setTail] = useState<Tail | null>(null)
  const [discovery, setDiscovery] = useState<Discovery>(emptyDiscovery)
  const [logs, setLogs] = useState<Log[]>([])
  const [page, setPage] = useState<Page>("Overview")
  const [menuOpen, setMenuOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")

  const loadSession = useCallback(async () => {
    const info = await request<Session>("/session")
    setSession(info)
    if (info.authenticated) setConfig(await request<Config>("/config"))
    else { setConfig(null); setStatus(null); setTail(null); setHw(null); setDiscovery(emptyDiscovery); setLogs([]); setPage("Overview") }
  }, [])
  const loadHardware = useCallback(async () => {
    const [inputs, outputs, caps, network] = await Promise.all([
      request<Hardware["inputs"]>("/devices/inputs"), request<Hardware["outputs"]>("/devices/outputs"),
      request<Hardware["caps"]>("/devices/capabilities"), request<{ interfaces: Interface[] }>("/system/network"),
    ])
    setHw({ inputs, outputs, caps, interfaces: network.interfaces })
  }, [])
  const loadTail = useCallback(async () => { setTail(await request<Tail>("/tailscale/status")) }, [])
  const loadDiscovery = useCallback(async () => { setDiscovery(await request<Discovery>("/discovery")) }, [])
  const authenticated = session?.authenticated ?? false

  useEffect(() => { void loadSession().catch(failure => setError(failure.message)) }, [loadSession])
  useEffect(() => {
    if (!authenticated) return
    let active = true
    let socket: WebSocket | undefined
    let timer: ReturnType<typeof setTimeout> | undefined
    function open() {
      if (!active) return
      socket = new WebSocket(`${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws/events`)
      socket.onmessage = (event) => { if (active) setStatus(JSON.parse(event.data) as Status) }
      socket.onclose = () => {
        if (!active) return
        void request<Session>("/session").then(info => { if (!info.authenticated) void loadSession() }).catch(() => undefined)
        timer = setTimeout(open, 2500)
      }
    }
    async function loadStatus() {
      try {
        const value = await request<Status>("/status")
        if (active) setStatus(value)
      } catch {
        if (active) void loadSession().catch(() => undefined)
      }
    }
    void loadStatus()
    void Promise.all([loadHardware(), loadTail(), loadDiscovery()]).catch(failure => { if (active) setError(failure.message) })
    open()
    const fallback = setInterval(() => { if (socket?.readyState !== WebSocket.OPEN) void loadStatus() }, 6000)
    return () => { active = false; clearTimeout(timer); clearInterval(fallback); socket?.close() }
  }, [authenticated, loadDiscovery, loadHardware, loadSession, loadTail])

  useEffect(() => {
    if (!authenticated) return
    let active = true
    async function update() {
      try {
        if (page === "Network" || !config?.setup_done) await loadTail()
        if (page === "Devices" || page === "Streaming" || !config?.setup_done) await loadDiscovery()
        if (page === "Diagnostics") {
          const entries = await request<Log[]>("/system/logs")
          if (active) setLogs(entries)
        }
      } catch {
        // WebSocket reconnect handles expired sessions. Keep last-known data meanwhile.
      }
    }
    void update()
    const interval = setInterval(() => void update(), 2200)
    return () => { active = false; clearInterval(interval) }
  }, [page, authenticated, config?.setup_done, loadTail, loadDiscovery])

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(""), 4000)
    return () => clearTimeout(timer)
  }, [notice])
  useEffect(() => { document.documentElement.dataset.theme = config?.theme ?? "system" }, [config?.theme])

  const edit: Edit = (key, value) => setConfig(previous => previous ? { ...previous, [key]: value } : previous)
  const run: Run = async (work, message) => {
    setBusy(true); setError(""); setNotice("")
    try { await work(); if (message) setNotice(message) }
    catch (failure) { setError((failure as Error).message) }
    finally { setBusy(false) }
  }
  function go(value: Page) { setPage(value); setMenuOpen(false) }

  if (!session) return <div className="entry"><div className="entry-inner"><Brand /><p role="status">{error || "Connecting to PiStream…"}</p>
    {error && <Button variant="outline" onClick={() => void loadSession().catch(failure => setError(failure.message))}>Retry</Button>}</div></div>
  if (!session.authenticated) return <Auth session={session} onDone={loadSession} />
  if (!config) return <div className="entry"><p role="status">{error || "Loading settings…"}</p></div>

  const savedConfig = config
  async function save(update: Partial<Config> = {}) {
    const payload: Partial<Config> = { ...savedConfig, ...update }
    delete payload.has_passphrase
    setConfig(await request<Config>("/config", "PATCH", payload))
  }
  const running = !!status && !["IDLE", "ERROR"].includes(status.stream.state)
  async function updateStatus() { setStatus(await request<Status>("/status")) }
  function action() {
    void run(async () => {
      if (running) await request("/stream/stop", "POST")
      else {
        await save()
        await request(savedConfig.role === "server" ? "/stream/start" : "/stream/connect", "POST",
          savedConfig.role === "client" ? {} : undefined)
      }
      await updateStatus()
    })
  }
  function connect(device?: Device) {
    void run(async () => {
      if (running) await request("/stream/stop", "POST")
      const values = device?.stream_port ? { remote_host: device.address, remote_port: device.stream_port } : {}
      await save(values)
      await request("/stream/connect", "POST", {})
      await updateStatus()
    })
  }
  const scan = () => void run(async () => setDiscovery(await request<Discovery>("/discovery/scan", "POST")))
  const feedback = <>{error && <div className="notice danger" role="alert"><CircleAlert size={17} />{error}<button className="icon-button" type="button" aria-label="Dismiss error" onClick={() => setError("")}><X size={16} /></button></div>}
    {notice && <div className="notice success" role="status"><Check size={17} />{notice}</div>}</>
  if (!config.setup_done) {
    return <>{(error || notice) && <div className="wizard-feedback">{feedback}</div>}<Wizard config={config} edit={edit} status={status}
      hardware={hw} discovery={discovery} tail={tail} run={run} busy={busy} refreshTail={loadTail} refreshHardware={loadHardware}
      scan={scan} action={action} advance={(step, done = false) => void run(() => save({ setup_step: Math.min(step, 8), setup_done: done }))} /></>
  }

  return <div className="shell">
    <aside className={`sidebar ${menuOpen ? "open" : ""}`}>
      <Brand />
      <nav aria-label="Main navigation">{sections.map(({ icon: Icon, name }) => <button key={name} type="button"
        className={page === name ? "nav-link active" : "nav-link"} aria-current={page === name ? "page" : undefined} onClick={() => go(name)}>
        <Icon size={18} />{name}{page === name && <ChevronRight className="nav-arrow" size={14} />}</button>)}</nav>
      <div className="sidebar-bottom"><div className="sidebar-device"><span className="sidebar-device-icon"><Monitor size={16} /></span>
        <div><strong>{status?.device ?? config.name}</strong><small>{config.role === "server" ? "Transmitter" : "Receiver"}</small></div></div>
        <button type="button" className="nav-link" onClick={() => void run(async () => { await request("/session/logout", "POST"); await loadSession() })}><LogOut size={17} />Sign out</button></div>
    </aside>
    {menuOpen && <button type="button" className="mobile-scrim" aria-label="Close navigation" onClick={() => setMenuOpen(false)} />}
    <div className="workspace"><header className="topbar">
      <Button className="menu-button" variant="ghost" onClick={() => setMenuOpen(!menuOpen)} aria-label="Toggle navigation" aria-expanded={menuOpen}><Menu size={21} /></Button>
      <div className="crumb"><span>{status?.device ?? config.name}</span><ChevronRight size={14} />{page}</div>
      <div className="top-meta">{status?.demo && <Badge tone="pending">Demo mode</Badge>}
        <Badge tone={status?.tailscale === "Running" ? "good" : ""}>{status?.tailscale === "Running" ? "Tailscale connected" : "Local network"}</Badge></div>
    </header>
    <main className="content">
      <div className="heading"><div><h1>{page}</h1><p>{sections.find(item => item.name === page)?.description}</p></div>
        {page === "Overview" && status && <span className="version">v{status.version}</span>}</div>
      {feedback}
      {page === "Overview" && <Overview config={config} status={status} go={go} action={action} disabled={busy} />}
      {page === "Streaming" && <div className="page-stack">
        <Card title="Operating mode"><Role config={config} edit={edit} /></Card>
        <div className="two-grid"><Card title={config.role === "server" ? "HDMI input" : "Server and outputs"} icon={<Monitor size={17} />}>
          <Source config={config} edit={edit} hw={hw} discovery={discovery} demo={Boolean(status?.demo)} /></Card>
          <Card title="Media quality" icon={<SlidersHorizontal size={17} />}><Quality config={config} edit={edit} hw={hw} /></Card></div>
        <Card title="SRT transport" icon={<Cable size={17} />}><Transport config={config} edit={edit} hw={hw} /></Card>
        {running && <p className="muted">Volume and mute apply immediately. Restart the stream to apply other changes.</p>}
        <div className="actions"><Button disabled={busy} onClick={action}>{running ? <Square size={16} /> : <Play size={16} />}
          {running ? (config.role === "server" ? "Stop stream" : "Disconnect") : (config.role === "server" ? "Start stream" : "Connect")}</Button>
          <Button variant="outline" disabled={busy} onClick={() => void run(() => save(), "Streaming settings saved.")}>Save settings</Button></div>
      </div>}
      {page === "Network" && <NetworkPanel tail={tail} interfaces={hw?.interfaces ?? []} refresh={loadTail} run={run} busy={busy} />}
      {page === "Devices" && <Devices config={config} edit={edit} discovery={discovery} onConnect={connect} onRefresh={scan} busy={busy} />}
      {page === "Diagnostics" && <Diagnostics hw={hw} status={status} logs={logs} run={run} refresh={loadHardware} />}
      {page === "Settings" && <Settings config={config} edit={edit} run={run} save={() => save()} busy={busy} activePort={status?.port}
        afterReset={loadSession} afterRestore={async () => { setConfig(await request<Config>("/config")); await updateStatus() }} />}
    </main></div>
  </div>
}
