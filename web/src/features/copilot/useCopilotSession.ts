import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

import { createConversation } from "../../api/agent";
import { useConversation } from "../agent/useConversation";

import type { PageContext } from "../../api/intents";
import type { Conversation, ExecutionMode } from "../../api/types";

type PendingSend = {
  id: string;
  content: string;
  context?: PageContext;
  mode: ExecutionMode;
  onUnsent?: () => void;
};

const defaultBudget = {
  conversation_tokens: 100000,
  daily_tokens: 1000000,
  conversation_usd: "1",
  daily_usd: "10",
};

/** Manage a lazy copilot conversation that fetches nothing while closed and creates only on send. */
export function useCopilotSession({
  open,
  datasetId,
  scope = datasetId,
  onConversation,
}: {
  open: boolean;
  datasetId: string;
  scope?: string;
  onConversation?: (id: string) => void;
}) {
  const [binding, setBinding] = useState({ id: "", datasetId: "" });
  const conversationId = binding.datasetId === datasetId ? binding.id : "";
  const [seedConversation, setSeedConversation] = useState<Conversation | null>(
    null,
  );
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState("");
  const [contextEnabled, setContextEnabled] = useState(true);
  const pendingRef = useRef<PendingSend | null>(null);

  // A first message belongs to the exact view in which it was submitted.
  // Invalidate it immediately so a late response cannot clear a newer send.
  const cancelPending = useCallback(() => {
    const pending = pendingRef.current;
    if (!pending) return;
    pendingRef.current = null;
    setCreating(false);
    pending.onUnsent?.();
  }, []);
  useLayoutEffect(
    () => cancelPending,
    [open, scope, datasetId, contextEnabled, cancelPending],
  );

  const session = useConversation(open ? conversationId : "");
  const sendRef = useRef(session.send);

  useEffect(() => {
    sendRef.current = session.send;
  }, [session.send]);

  useEffect(() => {
    const pending = pendingRef.current;
    if (!open || !pending?.id || conversationId !== pending.id) return;
    pendingRef.current = null;
    void sendRef.current(pending.content, pending.context, pending.mode);
  }, [open, conversationId]);

  async function sendMessage(
    content: string,
    activeContext?: PageContext,
    mode: ExecutionMode = "auto",
    onUnsent?: () => void,
  ) {
    const trimmed = content.trim();
    if (!open || !trimmed || pendingRef.current || session.live.running) return;
    const attached = contextEnabled ? activeContext : undefined;
    if (attached?.dataset_id && attached.dataset_id !== datasetId) return;
    setCreateError("");
    if (conversationId) {
      await session.send(trimmed, attached, mode);
      return;
    }
    const pending: PendingSend = {
      id: "",
      content: trimmed,
      context: attached,
      mode,
      onUnsent,
    };
    pendingRef.current = pending;
    setCreating(true);
    try {
      const target = contextEnabled ? (attached?.dataset_id ?? datasetId) : "";
      const created = await createConversation(target, false, defaultBudget);
      if (pendingRef.current !== pending) return;
      pending.id = created.conversation.id;
      setCreating(false);
      setSeedConversation(created.conversation);
      setBinding({ id: created.conversation.id, datasetId });
      onConversation?.(created.conversation.id);
    } catch (reason) {
      if (pendingRef.current !== pending) return;
      cancelPending();
      setCreateError(reason instanceof Error ? reason.message : String(reason));
    }
  }

  function resetSession() {
    cancelPending();
    setBinding({ id: "", datasetId: "" });
    setSeedConversation(null);
    setCreateError("");
  }

  const conversation =
    session.value ??
    (seedConversation && seedConversation.id === conversationId
      ? seedConversation
      : null);

  return {
    conversationId,
    conversation,
    live: session.live,
    busy: creating || session.live.running,
    error: createError || session.error || session.live.error,
    contextEnabled,
    setContextEnabled,
    sendMessage,
    resetSession,
    reload: session.reload,
    resume: session.resume,
    rejectAndReplan: session.rejectAndReplan,
    stop: async () => {
      if (pendingRef.current) cancelPending();
      else await session.stop();
    },
  };
}
