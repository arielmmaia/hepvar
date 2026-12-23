import { request, streamText, type ChatTurn } from "./api";

export type Provider = "anthropic" | "ncbi" | "alphagenome";
export type ProviderStatus = "missing" | "configured";

export interface SetupStatus {
  anthropic: ProviderStatus;
  ncbi: ProviderStatus;
  alphagenome: ProviderStatus;
  ready: boolean; // the Anthropic key is set; the other two are optional
}

export interface SaveResponse {
  ok: boolean;
  provider: Provider;
  error?: string | null;
}

export async function getSetupStatus(): Promise<SetupStatus> {
  return (await request("/api/setup/status")).json();
}

export async function saveKey(provider: Provider, value: string): Promise<SaveResponse> {
  return (await request("/api/setup/keys", { provider, value })).json();
}

export async function validateExistingKey(provider: Provider): Promise<SaveResponse> {
  return (await request(`/api/setup/validate/${provider}`, undefined, "POST")).json();
}

export function streamSetupChat(history: ChatTurn[], question: string, onDelta: (t: string) => void) {
  return streamText("/api/setup/chat", { history, question }, onDelta);
}
