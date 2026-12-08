export type Config = {
  name: string; role: "server" | "client"; source: "capture" | "test"; video_device: string;
  capture_format: string; audio_input: string; audio_output: string; audio_enabled: boolean; display: string;
  render: string; idle_screen: string; volume: number; muted: boolean; width: number; height: number;
  fps: number; video_kbps: number; audio_kbps: number; encoder: string; decoder: string; network: string;
  srt_port: number; latency_ms: number; has_passphrase: boolean; passphrase?: string; remote_host: string;
  remote_port: number; dashboard_port: number; resume: boolean; reconnect: boolean; retry_seconds: number;
  theme: "system" | "light" | "dark"; setup_step: number; setup_done: boolean;
}
export type Log = { time: string; level: string; message: string }
export type Interface = { name: string; address: string; scope: string }
export type Status = {
  device: string; role: Config["role"]; version: string; port: number; demo: boolean;
  stream: { state: string; error: string | null; codec: string | null; binding: Interface | null; role: string | null };
  stats: { width?: number; height?: number; fps?: number; video_kbps?: number; clients?: number; video_frames?: number;
    audio_buffers?: number; av_pts_delta_ms?: number; transport?: Record<string, number | boolean> };
  metrics: { cpu_percent?: number; memory_percent?: number; temperature_c?: number; throughput_kbps?: number; uptime_seconds?: number };
  tailscale: string | null; warnings: Log[]; tail_job: Job;
}
export type Session = { authenticated: boolean; needs_admin: boolean; username: string | null }
export type Device = { id: string; name: string; role: Config["role"]; online: boolean; address: string;
  dashboard_port: number; stream_port: number | null; available: boolean; hostname: string; network: string }
export type Discovery = { scanning: boolean; devices: Device[] }
export type Preset = { name: string; width: number; height: number; fps: number; video_kbps: number; supported: boolean }
export type Video = { id: string; node: string; name: string; usb: string | null;
  modes: { format: string; width: number; height: number; fps: number }[] }
export type Hardware = {
  inputs: { video: Video[]; audio: { id: string; name: string }[]; presets: Preset[] };
  outputs: { displays: { id: string; name: string; type: string }[]; audio: { id: string; name: string }[] };
  caps: { encoders: string[]; decoders: string[]; elements: string[]; version?: string; error?: string };
  interfaces: Interface[];
}
export type Job = { state: string; message: string | null; auth_url: string | null }
export type Tail = { installed: boolean; service_running: boolean; state: string; ip: string | null; hostname: string;
  tailnet: string | null; peers: { name: string; online: boolean; address: string; connection: string | null }[]; job: Job }

export async function request<T>(path: string, method = "GET", body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    method,
    headers: { "Content-Type": "application/json", "X-PiStream": "1" },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "same-origin",
    signal,
  })
  const data = await response.json()
  if (!response.ok) {
    const fields = data.fields as { field: string; message: string }[] | undefined
    throw new Error(fields?.length ? fields.map(item => item.message).join(" ") : data.error || `Request failed (${response.status}).`)
  }
  return data as T
}
