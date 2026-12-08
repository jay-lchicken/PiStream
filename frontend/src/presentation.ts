export const stateLabels: Record<string, string> = {
  IDLE: "Idle", STARTING: "Starting", STREAMING: "Streaming", CONNECTING: "Connecting",
  RECONNECTING: "Reconnecting", WAITING_FOR_INPUT: "Waiting for input",
  WAITING_FOR_SERVER: "Waiting for server", STOPPING: "Stopping", ERROR: "Error",
}

export function metric(value: number | null | undefined, unit: string) {
  return value == null ? "Unavailable" : `${value.toLocaleString(undefined, { maximumFractionDigits: 1 })}${unit}`
}

export function uptime(seconds: number | undefined) {
  if (seconds == null) return "Unavailable"
  const hours = Math.floor(seconds / 3600)
  return hours >= 24 ? `${Math.floor(hours / 24)}d ${hours % 24}h` : `${hours}h ${Math.floor(seconds / 60) % 60}m`
}
