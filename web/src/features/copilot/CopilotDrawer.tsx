import { useEffect, useState } from "react";

import { exportConversationUrl } from "../../api/agent";
import { readRoute } from "../../app/routing";
import { Icon } from "../../components/Icon";
import { useI18n } from "../../i18n/useI18n";
import { AgentCallTree } from "../agent/AgentCallTree";
import { agentHref } from "../agent/agentLink";
import { ConversationTranscript } from "../agent/ConversationTranscript";
import { MessageComposer } from "../agent/MessageComposer";
import { RejectedPlanBar } from "../agent/RejectedPlanBar";

import { CopilotContextBar } from "./CopilotContextBar";
import { CopilotFrame } from "./CopilotFrame";
import { CopilotQuickPrompts } from "./CopilotQuickPrompts";
import { useCopilotDraft } from "./useCopilotDraft";
import { useCopilotSession } from "./useCopilotSession";

import type { CopilotContextSummary } from "./pageContext";
import type { ExecutionMode } from "../../api/types";
import type { LineageTarget } from "../../app/navigation";
import type { Route } from "../../app/routing";

/** Global right-side proofreading copilot drawer anchored inside the workspace shell. */
export function CopilotDrawer({
  open,
  route = readRoute(),
  summary,
  draftPrompt,
  onClearDraft,
  onToggle,
  onClose,
  onConversation,
  onOpenReceipt,
  onDataChanged,
}: {
  open: boolean;
  route?: Route;
  summary: CopilotContextSummary;
  draftPrompt: string;
  onClearDraft: () => void;
  onToggle: () => void;
  onClose: () => void;
  onConversation?: (id: string) => void;
  onOpenReceipt: (target: LineageTarget) => void;
  onDataChanged: () => void;
}) {
  const { t } = useI18n();
  const [mode, setMode] = useState<ExecutionMode>("auto");
  const draft = useCopilotDraft(draftPrompt);
  const session = useCopilotSession({
    open,
    datasetId: summary.datasetId,
    scope: JSON.stringify(summary.context),
    onConversation,
  });

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (
        event.isComposing ||
        event.defaultPrevented ||
        document.querySelector("dialog[open]")
      )
        return;
      if (
        (event.metaKey || event.ctrlKey) &&
        !event.shiftKey &&
        !event.altKey &&
        event.key.toLowerCase() === "j"
      ) {
        event.preventDefault();
        onToggle();
        return;
      }
      if (open && event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open, onToggle, onClose]);

  if (!open) return null;

  const blocked = !!summary.unavailable && session.contextEnabled;
  const activeContext =
    session.contextEnabled && !blocked ? summary.context : undefined;
  const fullPageHref = session.conversationId
    ? `${agentHref(activeContext ?? {})}&conversation=${encodeURIComponent(session.conversationId)}`.replace(
        "?&",
        "?",
      )
    : agentHref(activeContext ?? {}, draftPrompt || undefined);

  function handleSend(text: string, executionMode = mode, original = text) {
    if (blocked) return;
    onClearDraft();
    void session.sendMessage(text, summary.context, executionMode, () => {
      draft.recover(original);
    });
  }

  return (
    <CopilotFrame>
      <header className="copilot-header">
        <div className="copilot-title-group">
          <h2 className="copilot-title">{t("copilotTitle")}</h2>
          {!session.conversationId && (
            <p className="muted small">{t("copilotSubtitle")}</p>
          )}
        </div>
        <div className="copilot-header-actions">
          {session.conversation && (
            <a
              className="button ghost small"
              href={exportConversationUrl(session.conversation.id, "markdown")}
              download
            >
              {t("exportConversationReport")}
            </a>
          )}
          {session.conversationId && (
            <button
              type="button"
              className="button ghost small"
              disabled={session.busy}
              onClick={() => {
                session.resetSession();
              }}
            >
              {t("copilotNewChat")}
            </button>
          )}
          <a
            className="button ghost small"
            href={fullPageHref}
            onClick={onClose}
          >
            {t("copilotOpenFull")}
          </a>
          <button
            type="button"
            className="icon-button copilot-close"
            aria-label={t("copilotClose")}
            onClick={onClose}
          >
            <Icon name="close" size={16} />
          </button>
        </div>
      </header>
      <CopilotContextBar
        chips={summary.chips}
        unavailable={summary.unavailable}
        enabled={session.contextEnabled}
        onToggle={() => {
          session.setContextEnabled((current) => !current);
        }}
      />
      {session.error && (
        <div className="error-banner copilot-error" role="alert">
          <span>{session.error}</span>
        </div>
      )}
      <div className="copilot-body">
        {session.conversation && (
          <AgentCallTree
            key={`tree:${session.conversation.id}`}
            conversationId={session.conversation.id}
            revision={session.conversation.events.length}
            budget={session.conversation.config.budget}
          />
        )}
        {session.conversation ? (
          <ConversationTranscript
            conversation={session.conversation}
            live={session.live}
            busy={session.busy}
            context={activeContext}
            onResolved={() => {
              session.reload();
              onDataChanged();
            }}
            onOpenReceipt={onOpenReceipt}
            onReply={handleSend}
            onReplan={async (planId, guidance) => {
              await session.rejectAndReplan(planId, guidance);
              onDataChanged();
            }}
            onResume={(planId) => {
              void session.resume(planId).then(onDataChanged);
            }}
            onEscalateAgent={(request) => {
              handleSend(request, "agent");
            }}
          />
        ) : (
          <div className="copilot-empty">
            <p className="copilot-empty-title">{t("copilotEmptyTitle")}</p>
            <p className="muted small">{t("copilotEmptyHint")}</p>
          </div>
        )}
        {!session.conversation?.messages.length && session.contextEnabled && (
          <CopilotQuickPrompts
            route={route}
            summary={summary}
            busy={session.busy || blocked}
            onSend={handleSend}
          />
        )}
        {session.conversation && (
          <RejectedPlanBar
            key={`replan:${session.conversation.id}`}
            conversation={session.conversation}
            busy={session.busy}
            onReplan={async (planId, guidance) => {
              await session.rejectAndReplan(planId, guidance);
              onDataChanged();
            }}
          />
        )}
      </div>
      <footer className="copilot-footer">
        {draft.restored && (
          <p className="small" role="status">
            {t("copilotDraftRestored")}
          </p>
        )}
        {draft.savedCount > 0 && (
          <button
            type="button"
            className="text-button"
            disabled={session.busy}
            onClick={draft.swap}
          >
            {t("copilotSwapDraft", { count: draft.savedCount })}
          </button>
        )}
        <MessageComposer
          draft={draft}
          inputId="copilot-message"
          disabled={blocked}
          busy={session.busy}
          onSend={(text) => {
            handleSend(text, mode, draft.value);
          }}
          mode={mode}
          onModeChange={setMode}
          onStop={() => {
            void session.stop();
          }}
        />
      </footer>
    </CopilotFrame>
  );
}
