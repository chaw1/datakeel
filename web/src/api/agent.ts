import { readServerSentEvents } from "../lib/sse";

import { get, post, requireSuccess } from "./client";

import type {
  AgentEvent,
  CallTree,
  Conversation,
  ConversationCreate,
  ConversationDefaults,
  MessageInput,
  ResumeInput,
  RejectReplanInput,
} from "./types";

const events: AgentEvent["event"][] = [
  "text",
  "text_delta",
  "planner_stage",
  "tool_call",
  "tool_result",
  "plan",
  "receipt",
  "stopped",
  "done",
  "route",
  "intent",
];
export function parseAgentEvent(data: string): AgentEvent {
  const value: unknown = JSON.parse(data);
  if (
    !value ||
    typeof value !== "object" ||
    !("event" in value) ||
    !("id" in value) ||
    typeof value.id !== "string" ||
    !events.some((event) => event === value.event)
  )
    throw new Error("Invalid Agent stream event");
  if ("text" in value && value.text !== null && typeof value.text !== "string")
    throw new Error("Invalid Agent text event");
  if (
    "stage" in value &&
    value.stage !== null &&
    !["context", "parse", "resolve", "validate", "plan", "ready"].some(
      (stage) => stage === value.stage,
    )
  )
    throw new Error("Invalid Agent planner stage");
  return value as AgentEvent;
}
const providers: ConversationDefaults["provider"][] = [
  "fake",
  "openai",
  "anthropic",
];

const problems: NonNullable<ConversationDefaults["problem"]>[] = [
  "no_model_key",
  "unrouted_endpoint",
];

/** The configured model, or the offline demo with the configuration problem behind it. */
async function conversationDefaults(): Promise<ConversationDefaults> {
  const fallback: ConversationDefaults = {
    provider: "fake",
    model: "fake-demo",
  };
  try {
    const value = await get<Partial<ConversationDefaults>>(
      "/api/agent/conversations/definitions/provider",
    );
    if (
      !value.provider ||
      !providers.includes(value.provider) ||
      typeof value.model !== "string" ||
      !value.model
    )
      return fallback;
    const problem =
      value.problem && problems.includes(value.problem) ? value.problem : null;
    return {
      provider: value.provider,
      model: value.model,
      problem,
      endpoint: typeof value.endpoint === "string" ? value.endpoint : null,
    };
  } catch {
    return fallback;
  }
}

/** Create a conversation; `setup` says when no configured model could be used. */
export async function createConversation(
  datasetId: string,
  dryRun: boolean,
  budget: ConversationCreate["budget"],
): Promise<{ conversation: Conversation; setup: ConversationDefaults }> {
  const setup = await conversationDefaults();
  const { provider, model } = setup;
  const body: ConversationCreate = {
    dataset_id: datasetId || null,
    provider,
    model,
    dry_run: dryRun,
    budget,
    max_turns: 12,
    max_output_tokens: 1024,
  };
  const conversation = await post<Conversation>(
    "/api/agent/conversations",
    body,
  );
  return { conversation, setup };
}
async function streamTurn(
  id: string,
  endpoint: "messages" | "resume" | "reject-replan",
  body: MessageInput | ResumeInput | RejectReplanInput,
  onEvent: (event: AgentEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const response = await fetch(
    `/api/agent/conversations/${encodeURIComponent(id)}/${endpoint}`,
    {
      method: "POST",
      headers: {
        Accept: "text/event-stream",
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
      signal,
    },
  );
  await requireSuccess(response);
  if (
    !response.body ||
    !response.headers.get("Content-Type")?.includes("text/event-stream")
  )
    throw new Error("Expected an Agent event stream");
  let complete = false;
  for await (const frame of readServerSentEvents(response.body)) {
    const event = parseAgentEvent(frame.data);
    if (frame.event !== "message" && frame.event !== event.event)
      throw new Error("Agent event name does not match payload");
    onEvent(event);
    if (
      event.event === "done" &&
      (!event.agent_path || event.agent_path === "main")
    )
      complete = true;
  }
  if (!complete) throw new Error("Agent stream ended before the done event");
}

export function streamMessage(
  id: string,
  body: MessageInput,
  onEvent: (event: AgentEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  return streamTurn(id, "messages", body, onEvent, signal);
}

export function streamResume(
  id: string,
  body: ResumeInput,
  onEvent: (event: AgentEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  return streamTurn(id, "resume", body, onEvent, signal);
}

export function getCallTree(id: string): Promise<CallTree> {
  return get<CallTree>(
    `/api/agent/conversations/${encodeURIComponent(id)}/tree`,
  );
}

export function exportConversationUrl(
  id: string,
  format: "markdown" | "json" = "markdown",
): string {
  return `/api/agent/conversations/${encodeURIComponent(id)}/export?format=${format}`;
}

export function rejectAndReplanStream(
  conversationId: string,
  body: RejectReplanInput,
  handlers: { onEvent: (event: AgentEvent) => void; signal: AbortSignal },
): Promise<void> {
  return streamTurn(
    conversationId,
    "reject-replan",
    body,
    handlers.onEvent,
    handlers.signal,
  );
}
